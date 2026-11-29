"""Read and validate the TOML configuration before the workflow starts."""

from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
import tomllib

from .money import to_cents

RESULT_FILES = (
    "historical_summary.csv",
    "daily_simulation.csv",
    "policy_comparison.csv",
    "validation_report.txt",
    "report.txt",
)
MAX_GRID_SIZE = 36
MAX_RUNS_PER_PHASE = 50
SQLITE_MAX_INTEGER = 2**63 - 1


class ConfigError(ValueError):
    """A configuration error with the destination for its validation report."""

    def __init__(self, message: str, report_directory: Path, fallback_directory: Path):
        super().__init__(message)
        self.report_directory = report_directory
        self.fallback_directory = fallback_directory


@dataclass(frozen=True, slots=True)
class Paths:
    """Resolved input, database and output locations."""

    products: Path
    historical_sales: Path
    database: Path
    output_directory: Path


@dataclass(frozen=True, slots=True)
class Tuning:
    """Finite candidate grid and independent selection and evaluation settings."""

    thresholds: tuple[int, ...]
    quantities: tuple[int, ...]
    selection_runs: int
    evaluation_runs: int
    selection_seed: int
    evaluation_seed: int


@dataclass(frozen=True, slots=True)
class Config:
    """Validated settings in the units used by the application."""

    source: Path
    files: Paths
    days: int
    seed: int
    currency: str
    demand_model: str
    mean_source: str
    holding_cents: int
    order_cents: int
    fixed_threshold: int
    fixed_quantity: int
    up_to_threshold: int
    up_to_target: int
    extension: str
    tuning: Tuning | None

    def effective_settings(self) -> dict:
        """Return the settings as a JSON-compatible record for SQLite."""
        settings = asdict(self)
        settings["source"] = str(self.source)
        settings["files"] = {key: str(value) for key, value in asdict(self.files).items()}
        if self.tuning is not None:
            settings["tuning"].update(policy="fixed_quantity", objective="mean_operating_result")
        return settings


def _check_keys(
    table: dict, label: str, required: set[str], optional: set[str] | frozenset[str] = frozenset()
) -> None:
    if not isinstance(table, dict):
        raise ValueError(f"{label} must be a TOML table")
    missing = required - table.keys()
    unknown = table.keys() - required - optional
    if missing:
        raise ValueError(f"{label} is missing key(s): {', '.join(sorted(missing))}")
    if unknown:
        raise ValueError(f"{label} has unknown key(s): {', '.join(sorted(unknown))}")


def _integer(value: object, label: str, minimum: int = 0, maximum: int = SQLITE_MAX_INTEGER) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        if maximum == SQLITE_MAX_INTEGER:
            raise ValueError(f"{label} must be an integer of at least {minimum} in SQLite's integer range")
        raise ValueError(f"{label} must be an integer from {minimum} to {maximum}")
    return value


def _one_of(value: object, label: str, choices: tuple[str, ...]) -> str:
    if not isinstance(value, str) or value not in choices:
        valid = ", ".join(repr(choice) for choice in choices)
        raise ValueError(f"{label} must be one of {valid}")
    return value


def _cents(value: object, label: str) -> int:
    if type(value) not in (int, Decimal):
        raise ValueError(f"{label} must be a numeric amount in euros")
    try:
        return to_cents(Decimal(value))
    except ValueError as exc:
        raise ValueError(f"{label} {exc}") from exc


def _path(value: object, parent: Path, label: str) -> Path:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{label} must be a non-empty path string")
    return (parent / value).resolve()


def _safe_output_directory(output: Path, protected: set[Path]) -> bool:
    return output not in protected and all(
        (output / filename).resolve() not in protected for filename in RESULT_FILES
    )


def default_validation_directory(source: Path, *inputs: Path) -> Path:
    """Find a report destination next to the TOML that preserves known inputs."""
    directory = source.parent
    protected = {source, *inputs}
    while directory in protected or (directory / "validation_report.txt").resolve() in protected:
        directory /= "validation"
    return directory


def _config_error(source: Path, raw: dict, exc: Exception) -> ConfigError:
    parent = source.parent
    paths = []
    files = raw.get("files")
    if isinstance(files, dict):
        for key in ("products", "historical_sales", "database"):
            try:
                paths.append(_path(files.get(key), parent, f"files.{key}"))
            except (ValueError, OSError, RuntimeError):
                continue  # Invalid paths cannot identify a file to protect.
    fallback = default_validation_directory(source, *paths)
    output = fallback
    if isinstance(files, dict):
        try:
            configured = _path(files.get("output_directory"), parent, "files.output_directory")
            if _safe_output_directory(configured, {source, *paths}):
                output = configured
        except (ValueError, OSError, RuntimeError):
            pass  # An unreadable output setting falls back to the TOML directory.
    return ConfigError(f"{source}: {exc}", output, fallback)


def _choices(value: object, label: str, minimum: int) -> tuple[int, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a non-empty array of integers")
    if len(value) > MAX_GRID_SIZE:
        raise ValueError(f"{label} exceeds the {MAX_GRID_SIZE}-candidate grid limit")
    choices = tuple(_integer(item, f"{label}[{index}]", minimum) for index, item in enumerate(value))
    if len(set(choices)) != len(choices):
        raise ValueError(f"{label} must contain distinct values")
    return tuple(sorted(choices))


def _parse_tuning(table: dict) -> Tuning:
    _check_keys(
        table, "policy_tuning",
        {"policy", "objective", "thresholds", "quantities", "selection_runs", "evaluation_runs",
         "selection_seed", "evaluation_seed"},
    )
    _one_of(table["policy"], "policy_tuning.policy", ("fixed_quantity",))
    _one_of(table["objective"], "policy_tuning.objective", ("mean_operating_result",))
    thresholds = _choices(table["thresholds"], "policy_tuning.thresholds", 0)
    quantities = _choices(table["quantities"], "policy_tuning.quantities", 1)
    if len(thresholds) * len(quantities) > MAX_GRID_SIZE:
        raise ValueError(f"policy_tuning grid must contain at most {MAX_GRID_SIZE} candidates")
    selection_seed = _integer(table["selection_seed"], "policy_tuning.selection_seed")
    evaluation_seed = _integer(table["evaluation_seed"], "policy_tuning.evaluation_seed")
    if selection_seed == evaluation_seed:
        raise ValueError("policy_tuning evaluation_seed must differ from selection_seed")
    return Tuning(
        thresholds, quantities,
        _integer(table["selection_runs"], "policy_tuning.selection_runs", 1, MAX_RUNS_PER_PHASE),
        _integer(table["evaluation_runs"], "policy_tuning.evaluation_runs", 1, MAX_RUNS_PER_PHASE),
        selection_seed, evaluation_seed,
    )


def _parse_config(source: Path, raw: dict) -> Config:
    _check_keys(
        raw, "configuration",
        {"files", "simulation", "demand", "costs", "policies", "extension"},
        {"policy_tuning"},
    )
    files = raw["files"]
    _check_keys(files, "files", {"products", "historical_sales", "database", "output_directory"})
    paths = Paths(**{key: _path(value, source.parent, f"files.{key}") for key, value in files.items()})
    protected = {source, paths.products, paths.historical_sales, paths.database}
    if len(protected) != 4:
        raise ValueError("the TOML, both CSV inputs and the SQLite database must use distinct file paths")
    if not _safe_output_directory(paths.output_directory, protected):
        raise ValueError("an output path overlaps the configuration, database or CSV inputs")

    simulation = raw["simulation"]
    _check_keys(simulation, "simulation", {"days", "seed", "currency"})
    days = _integer(simulation["days"], "simulation.days", 1)
    seed = _integer(simulation["seed"], "simulation.seed")
    currency = _one_of(simulation["currency"], "simulation.currency", ("EUR",))

    demand = raw["demand"]
    _check_keys(demand, "demand", {"model", "mean_source"})
    model = _one_of(demand["model"], "demand.model", ("poisson",))
    mean_source = _one_of(demand["mean_source"], "demand.mean_source", ("historical_daily_mean",))

    costs = raw["costs"]
    _check_keys(costs, "costs", {"holding_per_unit_per_day", "fixed_per_product_order"})
    holding_cents = _cents(costs["holding_per_unit_per_day"], "costs.holding_per_unit_per_day")
    order_cents = _cents(costs["fixed_per_product_order"], "costs.fixed_per_product_order")

    policies = raw["policies"]
    _check_keys(policies, "policies", {"fixed_quantity", "order_up_to"})
    fixed = policies["fixed_quantity"]
    up_to = policies["order_up_to"]
    _check_keys(fixed, "policies.fixed_quantity", {"threshold", "quantity"})
    _check_keys(up_to, "policies.order_up_to", {"threshold", "target"})
    fixed_threshold = _integer(fixed["threshold"], "policies.fixed_quantity.threshold")
    fixed_quantity = _integer(fixed["quantity"], "policies.fixed_quantity.quantity", 1)
    up_to_threshold = _integer(up_to["threshold"], "policies.order_up_to.threshold")
    up_to_target = _integer(up_to["target"], "policies.order_up_to.target", up_to_threshold)

    _check_keys(raw["extension"], "extension", {"selected"})
    extension = _one_of(raw["extension"]["selected"], "extension.selected", ("", "policy_tuning"))
    tuning = None
    if extension == "policy_tuning":
        if "policy_tuning" not in raw:
            raise ValueError("policy_tuning must be configured when selected")
        tuning = _parse_tuning(raw["policy_tuning"])
    elif "policy_tuning" in raw:
        raise ValueError("remove the policy_tuning table or select the policy_tuning extension")

    return Config(
        source, paths, days, seed, currency, model, mean_source, holding_cents, order_cents,
        fixed_threshold, fixed_quantity, up_to_threshold, up_to_target, extension, tuning,
    )


def load_config(path: Path) -> Config:
    """Load a TOML file and resolve all paths relative to its directory."""
    try:
        source = path.resolve()
    except (OSError, RuntimeError) as exc:
        raise _config_error(path.absolute(), {}, exc) from exc
    try:
        with source.open("rb") as handle:
            raw = tomllib.load(handle, parse_float=Decimal)
    except (OSError, ValueError) as exc:
        raise _config_error(source, {}, exc) from exc
    try:
        return _parse_config(source, raw)
    except (ValueError, OSError, RuntimeError) as exc:
        raise _config_error(source, raw, exc) from exc
