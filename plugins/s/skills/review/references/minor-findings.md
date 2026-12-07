# Minor findings

The skill reads this file when the breadth finder, or a single-context breadth
sweep, rates a minor defect.

A minor finding is usually `low`. Report it only when it names the
convention the change breaks: a nearby pattern, a documented rule or a claim
the change makes. A preference with no named convention is not a finding.
Use the category `maintainability` or `documentation`. A `documentation`
finding is low, or medium where it misleads an API consumer.

**Impact floor.** The low list names *kinds* of defect, not severities. Rate
every finding by what it does, not which kind it resembles: data loss, data
corruption, a security exposure, or a broken guarantee is `medium` or `high`
even when it arrives as one of those kinds. A swallowed error that loses a file
is not low. Concrete instances: a success response that hides a failure; a
cleanup path that drops the record and leaves the data, or the reverse; and an
error path that loses the only copy.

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
  line, and ask for the entry or the code to change. Category `documentation`, rated
  `low` (`medium` if it misleads an API consumer).
- **Reflex hit that is not.** An entry words a behaviour differently from the
  diff but describes the same behaviour. Wording alone is not a finding.

## A duplicated mapping table

- **Real finding.** The change adds a status-to-label table that repeats the
  one already in `labels.py`, so the two now drift. Name the original and
  propose importing it. Category `maintainability`.
- **Reflex hit that is not.** Two small tables that look alike but map
  different keys to different values. They share no source of truth.
