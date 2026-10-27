# MySQL migrations

`001_schema.sql` is frozen after Phase 1. Any schema change is a **new file** here:

```
<YYYYMMDDHHMM>_<area>_<what>.sql      e.g. 202611031530_booking_add_hold_expiry.sql
```

`make migrate` applies new files in filename order and records them in `schema_migrations`.
Never edit a migration that has already been merged; add another one instead.
