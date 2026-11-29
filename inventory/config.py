"""Read the TOML settings and check each section."""

from collections import namedtuple
from decimal import Decimal
from pathlib import Path
import tomllib

from .money import to_cents

RESULT_FILES = (
    "historical_summary.csv", "daily_simulation.csv", "policy_comparison.csv",
    "validation_report.txt", "report.txt",
)
MAX_GRID_SIZE = 36
MAX_RUNS_PER_PHASE = 50
SQLITE_MAX_INTEGER = 2**63 - 1

Paths = namedtuple("Paths", "products historical_sales database output_directory")
Tuning = namedtuple(
    "Tuning", "thresholds quantities selection_runs evaluation_runs selection_seed evaluation_seed"
)
Config = namedtuple(
    "Config",
    "source files days seed currency demand_model mean_source holding_cents order_cents "
    "fixed_threshold fixed_quantity up_to_threshold up_to_target extension tuning",
)


class ConfigError(ValueError):
    """Carry a settings error and locations where the CLI can report it."""

    def __init__(self, message: str, report_directory: Path, fallback_directory: Path):
        super().__init__(message)
        self.report_directory = report_directory
        self.fallback_directory = fallback_directory


def effective_settings(config: Config) -> dict:
    """Turn the settings into a dictionary that can be saved as JSON."""
    settings = config._asdict()
    settings["source"] = str(config.source)
    settings["files"] = {key: str(path) for key, path in config.files._asdict().items()}
    if config.tuning is not None:
        settings["tuning"] = config.tuning._asdict()
        settings["tuning"]["policy"] = "fixed_quantity"
        settings["tuning"]["objective"] = "mean_operating_result"
    return settings


def _check_keys(table: dict, label: str, required: tuple, optional: tuple = ()) -> None:
    if not isinstance(table, dict):
        raise ValueError(f"{label} must be a TOML table")
    missing = set(required) - table.keys()
    unknown = table.keys() - set(required) - set(optional)
    if missing:
        raise ValueError(f"{label} is missing key(s): {', '.join(sorted(missing))}")
    if unknown:
        raise ValueError(f"{label} has unknown key(s): {', '.join(sorted(unknown))}")


def _integer(value, label: str, minimum: int = 0, maximum: int = SQLITE_MAX_INTEGER) -> int:
    # Checking the exact type excludes TOML true and false.
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label} must be an integer from {minimum} to {maximum}")
    return value


def _choice(value, label: str, allowed: tuple) -> str:
    if value not in allowed:
        raise ValueError(f"{label} must be one of {allowed}")
    return value


def _cost(value, label: str) -> int:
    if type(value) not in (int, Decimal):
        raise ValueError(f"{label} must be a numeric amount in euros")
    try:
        return to_cents(Decimal(value))
    except ValueError as error:
        raise ValueError(f"{label} {error}") from error


def _path(value, directory: Path, label: str = "path") -> Path:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{label} must be a non-empty path string")
    return (directory / value).resolve()


def _safe_output(directory: Path, inputs: set, filenames: tuple = RESULT_FILES) -> bool:
    if directory in inputs:
        return False
    return all((directory / filename).resolve() not in inputs for filename in filenames)


def default_validation_directory(source: Path, *inputs: Path) -> Path:
    """Choose a report folder beside the TOML without overwriting an input."""
    normal = source.parent
    protected = {source, *inputs}
    if _safe_output(normal, protected, ("validation_report.txt",)):
        return normal
    folder = normal / "validation"
    suffix = 1
    while not _safe_output(folder, protected, ("validation_report.txt",)):
        folder = normal / f"validation_{suffix}"
        suffix += 1
    return folder


def _config_error(source: Path, raw: dict, error: Exception) -> ConfigError:
    files = raw.get("files")
    if not isinstance(files, dict):
        files = {}
    inputs = set()
    for name in ("products", "historical_sales", "database"):
        try:
            inputs.add(_path(files.get(name), source.parent))
        except (ValueError, OSError, RuntimeError):
            # This fallback only uses paths that can be read from the broken TOML.
            continue
    fallback = default_validation_directory(source, *inputs)
    output = fallback
    try:
        requested = _path(files.get("output_directory"), source.parent)
        if _safe_output(requested, {source, *inputs}):
            output = requested
    except (ValueError, OSError, RuntimeError):
        output = fallback
    return ConfigError(f"{source}: {error}", output, fallback)


def _grid_values(values, label: str, minimum: int) -> tuple:
    if not isinstance(values, list) or not values:
        raise ValueError(f"{label} must be a non-empty array of integers")
    if len(values) > MAX_GRID_SIZE:
        raise ValueError(f"{label} exceeds the {MAX_GRID_SIZE}-candidate grid limit")
    checked = []
    for index, value in enumerate(values):
        checked.append(_integer(value, f"{label}[{index}]", minimum))
    if len(set(checked)) != len(checked):
        raise ValueError(f"{label} must contain distinct values")
    return tuple(sorted(checked))


def _read_tuning(section: dict) -> Tuning:
    _check_keys(section, "policy_tuning", (
        "policy", "objective", "thresholds", "quantities", "selection_runs", "evaluation_runs",
        "selection_seed", "evaluation_seed",
    ))
    _choice(section["policy"], "policy_tuning.policy", ("fixed_quantity",))
    _choice(section["objective"], "policy_tuning.objective", ("mean_operating_result",))
    thresholds = _grid_values(section["thresholds"], "policy_tuning.thresholds", 0)
    quantities = _grid_values(section["quantities"], "policy_tuning.quantities", 1)
    if len(thresholds) * len(quantities) > MAX_GRID_SIZE:
        raise ValueError(f"policy_tuning grid must contain at most {MAX_GRID_SIZE} candidates")

    selection_runs = _integer(section["selection_runs"], "policy_tuning.selection_runs", 1, MAX_RUNS_PER_PHASE)
    evaluation_runs = _integer(section["evaluation_runs"], "policy_tuning.evaluation_runs", 1, MAX_RUNS_PER_PHASE)
    selection_seed = _integer(section["selection_seed"], "policy_tuning.selection_seed")
    evaluation_seed = _integer(section["evaluation_seed"], "policy_tuning.evaluation_seed")
    if selection_seed == evaluation_seed:
        raise ValueError("policy_tuning evaluation_seed must differ from selection_seed")
    return Tuning(thresholds, quantities, selection_runs, evaluation_runs, selection_seed, evaluation_seed)


def _read_settings(source: Path, raw: dict) -> Config:
    _check_keys(raw, "configuration", (
        "files", "simulation", "demand", "costs", "policies", "extension",
    ), ("policy_tuning",))

    files = raw["files"]
    _check_keys(files, "files", Paths._fields)
    paths = Paths(**{key: _path(value, source.parent, f"files.{key}") for key, value in files.items()})
    inputs = {source, paths.products, paths.historical_sales, paths.database}
    if len(inputs) != 4:
        raise ValueError("the TOML, both CSV inputs and the SQLite database need distinct paths")
    if not _safe_output(paths.output_directory, inputs):
        raise ValueError("an output path overlaps a configuration, database or input file")

    simulation = raw["simulation"]
    _check_keys(simulation, "simulation", ("days", "seed", "currency"))
    days = _integer(simulation["days"], "simulation.days", 1)
    seed = _integer(simulation["seed"], "simulation.seed")
    currency = _choice(simulation["currency"], "simulation.currency", ("EUR",))

    demand = raw["demand"]
    _check_keys(demand, "demand", ("model", "mean_source"))
    model = _choice(demand["model"], "demand.model", ("poisson",))
    mean_source = _choice(demand["mean_source"], "demand.mean_source", ("historical_daily_mean",))

    costs = raw["costs"]
    _check_keys(costs, "costs", ("holding_per_unit_per_day", "fixed_per_product_order"))
    holding = _cost(costs["holding_per_unit_per_day"], "costs.holding_per_unit_per_day")
    ordering = _cost(costs["fixed_per_product_order"], "costs.fixed_per_product_order")

    policies = raw["policies"]
    _check_keys(policies, "policies", ("fixed_quantity", "order_up_to"))
    fixed = policies["fixed_quantity"]
    up_to = policies["order_up_to"]
    _check_keys(fixed, "policies.fixed_quantity", ("threshold", "quantity"))
    _check_keys(up_to, "policies.order_up_to", ("threshold", "target"))
    fixed_threshold = _integer(fixed["threshold"], "policies.fixed_quantity.threshold")
    fixed_quantity = _integer(fixed["quantity"], "policies.fixed_quantity.quantity", 1)
    up_to_threshold = _integer(up_to["threshold"], "policies.order_up_to.threshold")
    up_to_target = _integer(up_to["target"], "policies.order_up_to.target", up_to_threshold)

    _check_keys(raw["extension"], "extension", ("selected",))
    extension = _choice(raw["extension"]["selected"], "extension.selected", ("", "policy_tuning"))
    tuning = None
    if extension == "policy_tuning":
        if "policy_tuning" not in raw:
            raise ValueError("policy_tuning must be configured when selected")
        tuning = _read_tuning(raw["policy_tuning"])
    elif "policy_tuning" in raw:
        raise ValueError("remove the policy_tuning table or select policy_tuning")

    return Config(
        source, paths, days, seed, currency, model, mean_source, holding, ordering,
        fixed_threshold, fixed_quantity, up_to_threshold, up_to_target, extension, tuning,
    )


def load_config(path: Path) -> Config:
    """Load a TOML file and resolve relative paths from its directory."""
    source = path.absolute()
    raw = {}
    try:
        source = source.resolve()
        with source.open("rb") as file:
            raw = tomllib.load(file, parse_float=Decimal)
        return _read_settings(source, raw)
    except (ValueError, OSError, RuntimeError) as error:
        raise _config_error(source, raw, error) from error
