# The licence count

These scripts made the count in the video "Free for Everyone. Except You."

They count public GitHub projects whose licence file carries [MITNC](https://github.com/the-shop/mitnc), version 1.0 ("MIT + No Claude") or 1.1 ("MIT + No Capture").

## Correction, December 26, 2026

My first count said 4,134. That was far too low. It used GitHub's search alone, and the search returned only a part of the projects. [MITNC Pulse](https://mitncpulse.dev), a public tracker, had a much longer list. I joined it with mine and opened every licence file myself. The result is 18,915.

## Run it

You need Python 3.9 or newer and the [GitHub CLI](https://cli.github.com), logged in with `gh auth login`. No other packages. The first two steps took 36 minutes, the third about 13.

```
python count/census.py --out census.json
python count/verify.py census.json --out confirmed.json
python count/wider.py confirmed.json --out wider.json
python count/tally.py wider.json
```

- `census.py` searches GitHub and lists every match.
- `verify.py` opens each licence file and keeps the ones that name the licence.
- `wider.py` downloads the MITNC Pulse list, joins the two, and opens every licence file with the same rules.
- `tally.py` leaves out forks, private projects and the licence's own repository, and prints the figures.

## Result, December 26, 2026, 20:15 UTC

| | Projects |
|---|---|
| Gathered from GitHub's search and MITNC Pulse | 19,449 |
| Didn't hold up | 534 |
| **Really on MITNC** | **18,915** |
| Version 1.0 | 17,501 |
| Version 1.1 | 1,414 |
| Created before the licence came out on December 19, 2026 | 17,045 |
| Different owners | 4,655 |

Of the 534, 211 use a different "No Claude" licence, 209 couldn't be opened, and 102 had no matching licence in the file. The other 12 are the licence authors' own repositories and duplicates.

Of the 1.0 projects, 26 link to the licence in a short file instead of copying it.

The run in the video used a shorter first version of `wider.py`, called `full.py` on screen. The rules are the same.

## Limits

- It's a minimum. A project that both GitHub's search and MITNC Pulse missed is missing here too. Other sites and forks aren't counted.
- The longer list comes from someone else's tracker. I opened every file on it, but I didn't build it.
- A licence file doesn't prove that every contributor agreed to it.
- The numbers change every hour, so your run will differ.

I'm on this list: fourteen of my projects, all on 1.1.
