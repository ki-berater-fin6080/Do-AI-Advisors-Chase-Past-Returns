# SEC Investment Company Series and Class list (not in the repository)

The completeness check of the agent fund universe (decision 23, `universe_check.csv`) used the SEC list
*Investment Company Series and Class Information* (sec.gov), file of 1 Jun 2026, downloaded by Jannek on 2 Dec 2026.
The file itself is not kept in the repository because of its size (Kim, review of PR #24, 3 Dec 2026).
`universe_check.csv` holds every series that the name filter selected, with series ID, CIK and EDGAR link,
so the check can be followed without the full list.

| | |
|---|---|
| Original file name | `investment-company-series-class-2026.csv` |
| Date of the list | 1 Jun 2026 |
| Downloaded | 2 Dec 2026 (Jannek) |
| Size | 8,008,039 bytes |
| Rows (without header) | 43,123 |
| SHA-256 | `5dba551d4800050ee399b19dd751655b29717f2565e42de71835422ad6af96e3` |

To repeat the check, download the list of 1 Jun 2026 from sec.gov, save it as
`data/agent/investment-company-series-class-2026.csv` (ignored by git) and compare the SHA-256 above.
