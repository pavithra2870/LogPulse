# RB-CLEAN: Mass cleanup

## RB-CLEAN-1: Watch for delete errors in {folder} over the next 15 minutes
- when: cleanup_just_started
- why: Most earlier mass cleanups were followed by them.
- impact: Delete errors are seen as soon as they start.
- risk: None. Only watching.
- helps: all
- sure: high
- effort: low
