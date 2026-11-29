# Design note

## Architecture

`cli.py` handles arguments and coordinates the workflow. `config.py` parses and validates TOML into typed settings. `validation.py` checks the two CSVs in memory before the workflow can import their rows. `database.py` sets up SQLite, imports the dataset, runs the historical SQL and saves simulation runs. `simulation.py` creates demand arrays and applies the daily inventory rules. `experiment.py` coordinates the core comparison and the policy-tuning extension. `reporting.py` exports the same results to CSV and a text report. The engine can run in a test without SQLite, files or a terminal.

A dictionary keyed by `(date, product_id)` holds validated sales. The composite key identifies duplicates and corresponds to the historical sales table’s primary key. A set of known product IDs supports reference checks, and sets of dates support coverage checks. Ordered product tuples and daily-result lists preserve the same order in the demand array, calculations and exports.

## Policies and cost

Both policies inherit the abstract `ReplenishmentPolicy.order(ending_stock)` interface. `FixedQuantity` requests a fixed quantity below threshold. `OrderUpTo` requests the difference between a target and closing stock below threshold. The same engine receives arrivals, sells stock, records unmet demand, charges holding costs and calls the policy to order. Each positive order for a product incurs the configured fixed fee.

Revenue and cost of goods sold (COGS) use the quantities actually sold. The operating result subtracts holding and ordering costs from gross profit. Integer cents preserve exact sums and allow direct comparisons before rounding. Final on-hand stock is valued at purchase cost. Orders placed on the last day incur a fee and are outstanding until the next morning.

## Database

- `products` uses `product_id` as its primary key.
- `historical_sales` references products and has a composite primary key of product and date. The queries join sales to catalogue prices, aggregate by product or category and rank products by summed units in an inclusive date range.
- `experiments` records the effective configuration, input window, horizon, seed and NumPy generator version.
- `simulation_runs` references an experiment and records the scenario, replicate, policy settings and root seed.
- `daily_simulation_results` references its run and product, with one row per run, day and product.

SQL values are passed as parameters. Primary and foreign keys enforce row identity and relationships. The import transaction preserves unchanged rows, and each run batch commits together with its daily rows. The saved-run query groups by run ID and sums the daily financial and stock outcomes.

## Demand and tuning

The model assumes historical sales equal demand. For each product, SQLite computes the mean from the full date window, including zero-sale days. NumPy samples a Poisson array with one row per future day and one column per product. Poisson counts vary around the product’s mean. Every policy sees the same demand array within a replication, which lets performance differences reflect the policy.

The tuning experiment compares nine threshold and quantity combinations on 20 replications. It selects the largest mean shop operating result. Ties favour the lower threshold, then the smaller quantity. Each root seed creates distinct child streams with `SeedSequence.spawn`. A second seed generates 20 fresh evaluation replications for the chosen policy and both defaults. Testing many settings can select a candidate that got lucky on those particular draws. The independent evaluation checks its performance after selection.

The model uses constant, independent demand rates and a reliable one-day lead time. Weekday patterns, supplier delays and relationships between products could change the outcome. The operating result excludes overhead and cash timing. The best setting depends on the grid, costs, demand and service objective.

## Hand trace for the oral exam

The automated five-day example starts with 3 units at €1.00 cost and €2.50 selling price. The threshold is 2, the order is 4, holding costs €0.10 per unit per day and each order costs €0.50. On day 1, demand of 2 leaves 1 unit and triggers an order of 4. On day 2, stock is 5 after the arrival. Demand of 7 sells all 5 units, loses 2 sales and triggers another order. Across five days the example earns €35.00 revenue, pays €14.00 COGS, €0.70 holding and €2.00 ordering, yielding €18.30 operating result. It ends with 1 on-hand unit worth €1.00 and 4 units outstanding.

During rehearsal, trace a row from `historical_sales.csv` through the product SQL mean into its NumPy column, then follow one order across consecutive days. Explain how changing the threshold comparison from `<` to `<=` would change the equality boundary and which test would catch it.
