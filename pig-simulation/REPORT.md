# When Should You Hold in Pig?

**Team members** [Student 1] and [Student 2]

## The game and research question

Pig is a two-player dice game. A roll of 2 through 6 adds to the turn total. Rolling a 1 loses the current turn's points and passes play to the opponent. Holding banks the turn total and also passes play. The first player to bank at least 100 points wins. We ask how the best roll-or-hold decision depends on both players' scores and how much it helps to know the opponent's strategy. [Pig rules](https://en.wikipedia.org/wiki/Pig_(dice_game))

### Strategies

| Strategy | Decision rule |
|---|---|
| Hold at 20 | Bank the turn total once it reaches 20. |
| Score-aware | Aim for 30 if the opponent has at least 80 points. Otherwise, aim for 15 if ahead by at least 20 and for 20 in all other cases. |
| Minimax | Choose the action that maximizes the chance of winning against an opponent who also makes the strongest available move. |
| Best response to Hold at 20 | Choose the action that maximizes the chance of winning against an opponent committed to Hold at 20. |

Every strategy rolls at the start of a turn and holds if it can bank enough points to win.

## Computing the policies

Let $V(i,j,t)$ be the current player's chance of winning under optimal play given their banked score $i$, the opponent's banked score $j$, and the current turn total $t$. If $i+t\ge100$, holding wins and $V=1$. Below that boundary, the action values are

$$H(i,j,t)=1-V(j,i+t,0)$$

$$R(i,j,t)=\frac{1-V(j,i,0)+\sum_{d=2}^{6}V(i,j,t+d)}{6}.$$

The first term in the rolling numerator handles a 1. The opponent takes over at the same scores, so the current player's win probability is one minus the opponent's. We take $V=\max(H,R)$ at positive turn totals and $V=R$ at zero.

The solver works down from high banked scores. A hold increases one player's score, so its value is already known when we reach the corresponding state. A successful roll increases the turn total, so we can also evaluate the totals in descending order. Busting links two fresh-turn states with the same pair of scores, one for each player. We solve those two values together by bisection. A change to the value after a bust affects a turn only in proportion to its bust probability, which is strictly below one, so the paired equations have a unique solution.

To compute a **best response**, we maximize over roll and hold on our turns and follow Hold at 20 on the opponent's turns. For a fixed policy, we propagate the probability of reaching each turn total, then add the probability of the outcomes that bust or bank points. The resulting fresh-turn value is $s+b(1-y)$, where $b$ is the probability of busting, $s$ is the contribution of the scoring outcomes to the win probability, and $y$ is the opponent's fresh-turn win probability. Once both policies are fixed, the two fresh-turn equations are linear and can be solved directly. This gives matchup predictions without sampling.

## Comparing predictions with play

We simulated 100,000 games per matchup using a fair die and seed 2026. The Python program stores the per-starter results in SQLite and reads them into pandas, where NumPy computes the sampling variance. Each strategy started 50,000 games. The table shows the first-listed strategy's win rate. The balanced prediction is the average of its probabilities when playing first and second.

| First-listed strategy vs. opponent | Model as first | Model as second | Model balanced | Simulation balanced |
|---|---:|---:|---:|---:|
| Score-aware vs. Hold at 20 | 55.011% | 48.112% | 51.562% | 51.525% |
| Minimax vs. Hold at 20 | 57.150% | 50.834% | 53.992% | 54.141% |
| Minimax vs. Score-aware | 57.123% | 51.002% | 54.062% | 53.962% |
| Best response vs. Hold at 20 | 58.737% | 52.238% | 55.487% | 55.546% |
| Best response vs. Minimax | 48.690% | 42.909% | 45.799% | 45.613% |

The largest gap between a balanced prediction and its simulated rate was 0.186 percentage points. At 100,000 games per matchup, the approximate 95% margin of sampling error was 0.31 percentage points, using separate binomial variances for the two starting positions.

Optimal self-play gave the starter a 53.059% chance to win. This rounds to the published result of 53.06%. Our best response to Hold at 20 also reproduces the paper's balanced matchup result of 55.49%. [Neller and Presser, *Optimal Play of the Dice Game Pig*, 2004](https://cs.gettysburg.edu/~tneller/papers/pig.pdf)

## Why opponent behavior matters

![Roll-or-hold decisions with 50 banked points. Each cell represents one opponent score and one turn total. Some combinations may be unreachable under the plotted policy.](policy-map.png)

When we have 50 banked points, the opponent has 75, and the turn total is 28, Minimax rolls and the best response holds. Most scoring turns under Hold at 20 bank 20 to 24 points, leaving the opponent short of a win from 75. An opponent willing to keep rolling can aim for the full 25. The two policies account for those different risks.

The Minimax decision can also reverse as the turn total rises. At banked scores of 50 to 65, it holds at 25 turn points and rolls at 45. From 45, a roll of 5 or 6 is enough to win immediately. A single holding threshold for each score pair cannot express this policy.

Knowing the opponent's rule improved the balanced win probability against Hold at 20 by **1.495 percentage points** over Minimax. The resulting best response slipped below 50% against Minimax. The advantage of tailoring a policy depends on whether the opponent follows the rule assumed by the solver.
