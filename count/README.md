# The licence count

These two scripts made the count in the video "Free for Everyone. Except You."

They count public GitHub projects whose `LICENSE` file carries [MITNC](https://github.com/the-shop/mitnc), version 1.0 ("MIT + No Claude") or 1.1 ("MIT + No Capture").

## Run it

You need Python 3.9 or newer and the [GitHub CLI](https://cli.github.com), logged in with `gh auth login`. No other packages. The full run took 36 minutes.

```
python count/census.py --out census.json
python count/verify.py census.json --out confirmed.json
```

`census.py` searches GitHub and lists every match. `verify.py` opens each licence file and keeps only the ones that really use the licence. Private projects your login can see are left out of the results.

## Result, December 26, 2026, 06:27 to 07:03 UTC

| | Projects |
|---|---|
| Found by the search | 4,449 |
| Something else: another licence, or only a mention | 315 |
| **Really on MITNC** | **4,134** |
| Version 1.0 | 3,891 |
| Version 1.1 | 243 |

Of the 1.0 projects, 26 link to the licence in a short file instead of copying it.

## Limits

- It's a minimum. GitHub's search doesn't index every project, and other file names, other sites and most forks are missed.
- A licence file doesn't prove that every contributor agreed to it.
- The numbers change every hour, so your run will differ.

I'm on this list: seven of my projects were found, all on 1.1. This repository uses 1.1 too, but the search missed it that morning. That's the first limit at work.
