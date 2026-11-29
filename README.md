# Small Business Inventory and Profitability Simulator

A Python command-line project for a fictional shop. It imports a catalogue and daily sales into SQLite, estimates demand with NumPy and compares two replenishment policies. The submitted configuration implements **Extension C, policy tuning**.

Start with `simulate()` in `inventory/simulation.py` to read the main daily loop. The [design note](docs/design_note.md) gives a short reading order from the policy classes to the reports.

## Reproduce the demonstration

Unzip the project and open a terminal in the `inventory_profitability` folder. Use Python **3.11 or later**. The reference outputs were generated with **Python 3.12.14**, **NumPy 2.3.5** and **SQLite 3.53.1**. NumPy is the only package to install. SQLite, TOML parsing and the test runner come with Python.

On macOS or Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

For a quick run, use `python -m inventory run`. To reproduce the full demonstration, use the commands below in order. On Windows, use `.\.venv\Scripts\python.exe` in place of `python` if the environment is inactive.

```sh
python -m inventory --config config/project.toml init
python -m inventory --config config/project.toml import
python -m inventory --config config/project.toml history --start 2026-02-01 --end 2026-02-28 --top 5
python -m inventory --config config/project.toml run
python -m inventory --config config/project.toml runs --experiment 1 --limit 6
python -m unittest discover -v
```

Open `results/policy_tuning/report.txt` for the comparison. With a fresh database, the first experiment saves 242 policy runs and 116,160 daily product rows. The selected fixed-quantity policy orders **20 units** when closing stock falls **below 10**. On 20 fresh replications its mean operating result was **€2,791.30**, with **97.45%** of demand fulfilled. The default fixed-quantity policy earned **€2,702.00** and fulfilled **99.98%**.

The submitted CSVs and reports come from the sequence above. `history` demonstrates a February ranking. The subsequent `run` restores the default full-window ranking in the submitted exports. The initial `import` adds 720 historical sales rows, so the validation report written by `run` counts 720 unchanged rows.

## Commands and persistence

| Command | Effect |
| --- | --- |
| `init` | Creates the configured database and its tables. It can be repeated. |
| `import` | Validates both configured CSVs, imports them in a transaction and writes the validation report. |
| `history [--start DATE] [--end DATE] [--top N]` | Queries the imported history and replaces `historical_summary.csv`. Dates filter the best-seller ranking inclusively. Product and category totals use the full window. Ties in units sold use ascending product ID. |
| `run [--start DATE] [--end DATE] [--top N]` | Validates and imports the inputs, computes SQL summaries, runs the simulation, appends a database experiment and replaces the result exports. The date options affect the ranking. Demand estimates use the complete historical window. |
| `runs [--experiment ID] [--limit N]` | Shows saved runs newest first. It sums daily results with SQL. |

Use `python -m inventory --help` or `python -m inventory run --help` for syntax. Place the optional global `--config` flag before the command. The default is `config/project.toml`. `run` can also create and populate a new database in one step.

The first import inserts the complete dataset. Repeated imports skip unchanged rows. A valid snapshot can add products or dates if it includes all existing rows unchanged and fills the shared date window. An edited or omitted existing product or sale causes the import to fail before writing rows. Use a new database path for a changed snapshot. This protects the link between saved experiments and the catalogue used by those runs.

Each `run` creates new experiment and run IDs in the same database. Identical data, settings, seeds and NumPy version reproduce the numerical results. Use a fresh extraction and the demonstration commands to reproduce the original IDs and validation counts as well. The packaged sample includes the exports. The commands create `working/inventory.sqlite`.

Exit codes are `0` for success, `2` for validation or argument errors and `1` for operational failures. Invalid configuration or data writes `validation_report.txt` and skips simulation. The report uses the configured output location when available and safe, with a fallback beside the TOML file. If a failed run follows a successful one, the previous simulation exports are still available under their original experiment ID. Each export is staged before replacing its predecessor.

## Configuration

All file paths and scenario settings are in `config/project.toml`. Relative paths use the resolved TOML file’s directory.

| Table | Keys and allowed values |
| --- | --- |
| `files` | `products`, `historical_sales`, `database`, `output_directory`. Use distinct input and database paths. |
| `simulation` | `days` is a positive integer. `seed` is a non-negative integer. `currency` is `"EUR"`. |
| `demand` | `model = "poisson"` and `mean_source = "historical_daily_mean"`. |
| `costs` | `holding_per_unit_per_day` and `fixed_per_product_order` are non-negative EUR amounts expressible in whole cents. |
| `policies.fixed_quantity` | `threshold` is non-negative. `quantity` is a positive integer. |
| `policies.order_up_to` | `threshold` is non-negative. `target` is an integer at least the threshold. |
| `extension` | `selected = "policy_tuning"` for the submitted experiment. An empty selection with the `policy_tuning` table removed runs the core comparison for development. |
| `policy_tuning` | `policy = "fixed_quantity"`, `objective = "mean_operating_result"`. Supply distinct integer `thresholds` and `quantities` in non-empty lists. The grid allows up to 36 pairs and each of `selection_runs` and `evaluation_runs` allows 1–50 replications. `selection_seed` and `evaluation_seed` are distinct non-negative integers. |

Both default policies use the same parameter values for all products. The trigger is strictly below threshold. The history and SQLite metrics use signed 64-bit integers for stored unit counts and cents.

## File schemas

CSV files are UTF-8 with a header, comma delimiters and a decimal point. Currency columns are euros without currency symbols or thousands separators. Dates use `YYYY-MM-DD`. Quantities are non-negative whole units. Text identifiers are case-sensitive. Input fields are trimmed.

**`data/products.csv`**

```text
product_id,name,category,purchase_cost,selling_price,initial_stock
```

IDs must be unique. Names and categories are required. Enter positive prices and costs with up to two decimal places. Initialise stock for the future simulation.

**`data/historical_sales.csv`**

```text
date,product_id,units_sold
```

Every product needs exactly one row per date over the shared window, including zero-sales days. The window runs from the earliest to the latest dated record and must contain at least 30 consecutive days. The course sample has eight products, 90 days and 720 rows. `tests/expected_historical_by_product.csv` contains the independent totals supplied with the assignment.

**`historical_summary.csv`**

```text
summary,start_date,end_date,rank,product_id,name,category,days,units_sold,mean_daily_units,revenue,cost_of_goods_sold,gross_profit
```

`summary` is `product`, `category` or `best_seller`. Rank applies to best sellers and the daily mean applies to product totals. Fields that lack a value for a summary type are blank.

**`daily_simulation.csv`**

```text
experiment_id,run_id,scenario,replicate,role,policy,threshold,fixed_quantity,order_up_to_target,seed,day,product_id,stock_before_arrival,units_received,demand,units_sold,units_lost,ending_stock,units_ordered,revenue,cost_of_goods_sold,gross_profit,holding_cost,ordering_cost,operating_result,outstanding_units
```

A row represents one product on one day in one saved run. Days and replicates start at 1. `seed` is the scenario root seed. `stock_before_arrival` is measured before receiving units. `ending_stock` comes after serving demand. `outstanding_units` counts final-day orders due after the horizon. The quantity or target field applies according to the policy type.

**`policy_comparison.csv`**

```text
experiment_id,run_id,scenario,replicate,role,policy,threshold,fixed_quantity,order_up_to_target,seed,aggregation,scope,product_id,replications,selected,demand,units_sold,units_lost,fulfilment_rate,revenue,cost_of_goods_sold,gross_profit,holding_cost,ordering_cost,operating_result,final_stock,final_inventory_value,outstanding_units,outstanding_product_orders
```

Filter `scenario=evaluation`, `aggregation=mean`, `scope=shop` for the three holdout results. `run` rows describe one replication. `mean` rows pool replications for a setting and leave the run ID and replicate blank. Each has shop and product scopes. `selected=1` identifies the winning candidate in selection and the tuned role in evaluation. `final_inventory_value` values on-hand units at purchase cost. Each positive final-day product order counts once in `outstanding_product_orders`.

All stored money and arithmetic use integer cents. Exports format euro amounts to two decimals. Averaged amounts and counts use half-up rounding to two decimals for display. Product means are exported to eight decimals, and demand fulfilment is a fraction to six decimals. The text report shows it as a percentage. The fraction is units sold divided by demand, pooled across replications in mean rows. Zero-demand rows leave this fraction blank and display `N/A` in the report. Calculations use unrounded source values.

**`validation_report.txt`** gives a pass/fail status with import counts or source locations and issues. **`report.txt`** contains the core comparison, selection and evaluation evidence, recommendation and assumptions.

## Design and presentation

- `docs/design_note.md` describes the architecture, data structures, modelling decisions and one hand trace.
- `docs/contributions_and_ai_use.md` records the roster, authoring status and AI verification.
- `docs/presentation.pptx` is the five-minute deck. Presenter notes include the schedule, demo and evidence sources.
