# RB-DEL: Delete errors

## RB-DEL-1: Do not restore these pieces; let the cleanup finish
- when: mostly_being_deleted
- why: {deleted:,} of {n:,} were being deleted anyway, so wanted data is not at risk.
- impact: No time is spent recovering data that nobody wants.
- risk: Low. Check first that the folder was meant to be deleted.
- helps: all
- sure: high
- effort: low

## RB-DEL-2: Delete big folders in smaller batches next time
- when: delete_errors_with_cleanup
- why: The errors came with the mass cleanup of {folder}.
- impact: Fewer delete requests reach each server at once.
- risk: Low. Cleanups take longer.
- helps: many
- sure: high
- effort: medium

## RB-DEL-3: Compare the block list on server {server} with the manager's list
- when: delete_errors_on_one_server
- why: It held {share}% of the affected pieces, far more than for healthy ones.
- impact: Finds pieces the server and the manager disagree about.
- risk: None. Read only.
- helps: many
- sure: medium
- effort: medium

## RB-DEL-4: Check that re-copied pieces are removed cleanly from their old servers
- when: affected_were_recopied
- why: Affected pieces had been copied again far more often than healthy ones.
- impact: Finds leftover copies that can fail on the next delete.
- risk: None. Read only.
- helps: some
- sure: medium
- effort: low
