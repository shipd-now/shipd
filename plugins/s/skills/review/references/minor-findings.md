# Minor findings

The skill reads this file when the breadth finder, or a single-context breadth
sweep, rates a minor defect.

A minor finding is `low` and never blocks. Report it only when it names the
convention the change breaks: a nearby pattern, a documented rule or a claim
the change makes. A preference with no named convention is not a finding.
Use the category `maintainability` or `documentation`.

## An identifier casing that breaks nearby code's convention

- **Real finding.** A new helper `fetchUserData` sits in a module where every
  neighbour is snake_case (`fetch_user_id`, `fetch_user_name`). Name the
  convention by citing the neighbours, and propose `fetch_user_data`. Category
  `maintainability`.
- **Reflex hit that is not.** A new module in a camelCase codebase uses
  camelCase. It matches its neighbours, so there is nothing to report.

## A CHANGELOG claim the code does not deliver

- **Real finding.** The CHANGELOG entry reads "adds retry with backoff", but
  the diff adds a retry loop with a fixed sleep. Cite the entry and the
  line, and ask for the entry or the code to change. Category `documentation`.
- **Reflex hit that is not.** An entry words a behaviour differently from the
  diff but describes the same behaviour. Wording alone is not a finding.

## A duplicated mapping table

- **Real finding.** The change adds a status-to-label table that repeats the
  one already in `labels.py`, so the two now drift. Name the original and
  propose importing it. Category `maintainability`.
- **Reflex hit that is not.** Two small tables that look alike but map
  different keys to different values. They share no source of truth.
