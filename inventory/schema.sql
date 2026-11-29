BEGIN;

CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY NOT NULL CHECK (length(product_id) > 0),
    name TEXT NOT NULL CHECK (length(name) > 0),
    category TEXT NOT NULL CHECK (length(category) > 0),
    purchase_cost_cents INTEGER NOT NULL CHECK (purchase_cost_cents > 0),
    selling_price_cents INTEGER NOT NULL CHECK (selling_price_cents > 0),
    initial_stock INTEGER NOT NULL CHECK (initial_stock >= 0)
);

CREATE TABLE IF NOT EXISTS historical_sales (
    product_id TEXT NOT NULL REFERENCES products(product_id),
    sale_date TEXT NOT NULL CHECK (length(sale_date) = 10),
    units_sold INTEGER NOT NULL CHECK (units_sold >= 0),
    PRIMARY KEY (product_id, sale_date)
);

CREATE INDEX IF NOT EXISTS historical_sales_by_date ON historical_sales(sale_date);

CREATE TABLE IF NOT EXISTS experiments (
    experiment_id INTEGER PRIMARY KEY,
    days INTEGER NOT NULL CHECK (days > 0),
    history_start TEXT NOT NULL,
    history_end TEXT NOT NULL CHECK (history_end >= history_start),
    history_rows INTEGER NOT NULL CHECK (history_rows > 0),
    seed INTEGER NOT NULL CHECK (seed >= 0),
    numpy_version TEXT NOT NULL,
    rng TEXT NOT NULL,
    effective_config_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS simulation_runs (
    run_id INTEGER PRIMARY KEY,
    experiment_id INTEGER NOT NULL REFERENCES experiments(experiment_id),
    scenario TEXT NOT NULL CHECK (scenario IN ('core', 'selection', 'evaluation')),
    replicate INTEGER NOT NULL CHECK (replicate > 0),
    role TEXT NOT NULL,
    policy TEXT NOT NULL CHECK (policy IN ('fixed_quantity', 'order_up_to')),
    threshold INTEGER NOT NULL CHECK (threshold >= 0),
    order_quantity_or_target INTEGER NOT NULL CHECK (
        (policy = 'fixed_quantity' AND order_quantity_or_target > 0) OR
        (policy = 'order_up_to' AND order_quantity_or_target >= threshold)
    ),
    seed INTEGER NOT NULL CHECK (seed >= 0),
    selected INTEGER NOT NULL CHECK (selected IN (0, 1)),
    UNIQUE (experiment_id, scenario, replicate, role, policy, threshold, order_quantity_or_target)
);

CREATE TABLE IF NOT EXISTS daily_simulation_results (
    run_id INTEGER NOT NULL REFERENCES simulation_runs(run_id),
    day INTEGER NOT NULL CHECK (day > 0),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    stock_before_arrival INTEGER NOT NULL CHECK (stock_before_arrival >= 0),
    units_received INTEGER NOT NULL CHECK (units_received >= 0),
    demand INTEGER NOT NULL CHECK (demand >= 0),
    units_sold INTEGER NOT NULL CHECK (units_sold = min(demand, stock_before_arrival + units_received)),
    ending_stock INTEGER NOT NULL CHECK (ending_stock = stock_before_arrival + units_received - units_sold),
    units_ordered INTEGER NOT NULL CHECK (units_ordered >= 0),
    revenue_cents INTEGER NOT NULL CHECK (revenue_cents >= 0),
    cost_of_goods_sold_cents INTEGER NOT NULL CHECK (cost_of_goods_sold_cents >= 0),
    holding_cost_cents INTEGER NOT NULL CHECK (holding_cost_cents >= 0),
    ordering_cost_cents INTEGER NOT NULL CHECK (
        ordering_cost_cents >= 0 AND (units_ordered > 0 OR ordering_cost_cents = 0)
    ),
    PRIMARY KEY (run_id, day, product_id)
);

COMMIT;
