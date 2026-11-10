# 0003: Runs are history and reviews never overwrite

Status: accepted

## Context

The first design kept one results row per paper and replaced it on each extraction. Re-running lost the earlier answer, and the owner's corrections had nowhere safe to live.

## Decision

Each extraction attempt is a row in `runs`, with its claims and evidence under it. A review (approve, edit, note) is a separate row in `reviews` pointing at a claim. The page shows the latest edit if there is one, otherwise the model's value, and always keeps the model's value available.

## Consequences

- Nothing the model said is ever changed or deleted because of a review.
- A new run starts without reviews; an older run keeps them and stays viewable.
- The old `extractions` table is kept but unused (migration 003 copied its rows).
- Saving claims again for an existing run would delete its reviews, so only new runs are written.
