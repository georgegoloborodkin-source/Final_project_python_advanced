# When Should You Hold in Pig?

Two strategies play each other without human input. The simulator rolls a fair virtual six-sided die and asks the current strategy whether to roll again or bank its points. It repeats the game with each strategy going first the same number of times. The win rates show how the strategies compare, and the mathematical model predicts those rates independently of the random rolls.

[Read the experiment report](REPORT.md)

## Run a two-strategy simulation

Open a terminal in `pig-simulation` and use Python 3.10 or later.

```sh
python -m pip install -r requirements.txt
python pig.py --matchup score-aware hold-20 --games-per-starter 1000 --seed 2026
```

In that example, the program plays 2,000 games and prints the Score-aware win rates. A printed starting position of `First` means Score-aware started those games. If a player rolls 5, then 2, then 1, the 7 points accumulated that turn are lost and the opponent takes over.

Run `python pig.py` to reproduce the five matchups and 500,000 games in the report. The output shows each starting position, the balanced win rates, and the approximate sampling margin when there are enough wins and losses to estimate it. Every simulation saves its results to `pig_results.sqlite3`. Run `python pig.py --report-run 1` to read run 1 again without rerolling the games. Use `--database PATH` to select a different database.

```sh
python -m unittest -v
```

## Where the course topics appear

| Course topic | Example in the project |
|---|---|
| Assignments, mutable and immutable values | `play_game` updates a list of banked scores. A `MatchResult` is an immutable named tuple. |
| Lists, tuples, unpacking, named tuples | The tournament iterates and unpacks pairs of strategy objects. SQLite inserts unpack each `MatchResult`. |
| Iteration and slicing | The tournament loops over matchups, games and starting positions. The solver slices the five scoring outcomes for a roll. |
| Comprehensions, generator expressions, `range`, strings | The solver builds score tables with comprehensions. The database inserts use a generator expression. Report labels use formatted strings. |
| Dictionaries and sets | The strategy registry maps names to objects. A set detects duplicate matchups and tracks which strategies to compute. |
| Truth values and control flow | The turn loop tests whether a roll busts or the selected strategy returns `True` for holding. |
| Functions and arguments | `run_tournament(*matchups, games_per_starter=50000, seed=2026, goal=100)` accepts a variable number of pairings and keyword arguments with defaults. |
| Modules, namespaces and scope | `game.py`, `solver.py`, `strategies.py` and `results.py` each own part of the program. The local die function uses the tournament's seeded generator. |
| Classes, methods and inheritance | `FixedThreshold`, `ScoreAware` and `ComputedStrategy` inherit from `Strategy` and implement `should_hold`. |
| SQL, SQLite, tables and relations | `runs` and `outcomes` are related by a foreign key. A parameterized `JOIN` loads a saved run. |
| NumPy and pandas | NumPy calculates per-starter win rates and sampling variances. pandas loads the SQL results and groups the starts into balanced matchup summaries. |
| Exceptions | Invalid options raise `ValueError`, and the CLI handles database errors. A failed insert rolls the entire run back. |
