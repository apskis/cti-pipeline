# Risk based alerting for the local Splunk

`genelabs_rba` is a small Splunk app. Instead of alerting on every odd event, each rule adds
points to a person or account. One alert is raised when the points add up. It is a simple
stand in for the risk features of Splunk Enterprise Security, which needs its own license.

## How it works

1. **Rules** (`Risk - ...`) each look for one behavior and write a scored event to the `risk`
   index, tagged with a MITRE ATT&CK technique.
2. **Identities** (`lookups/rba_identities.csv`) join a laptop and a mailbox to one person, so
   their points add up together. A name that is not listed is scored under its own name.
3. **The alert** runs every 5 minutes. It fires when someone has 100 points or more from at
   least two attack stages, and has gained risk since the last run. A rule counts once per
   person, so one noisy rule cannot raise an alert alone. The same score stays quiet for 24 hours.

## Use it

```
python scripts/splunk_rba.py install
python scripts/splunk_rba.py replay
python scripts/splunk_rba.py status
```

`replay` runs the rules over the BOTSv3 day (20 August 2018). Running it again adds nothing new.
In Splunk, open **Apps**, **GeneLabs Risk Alerting** for the dashboard, and **Activity**,
**Triggered Alerts** for the alerts. Everything shown is demo data, not GeneLabs activity.

## Move it to live data

1. Set `rba_data` in `default/macros.conf` to your index, and check each rule's field names.
2. Replace the rows in `lookups/rba_identities.csv`.
3. Set `enableSched = 1` on the rules. Each then runs hourly over the previous hour.
4. Tune the scores and `rba_min_score` against a normal week before anyone relies on the alert.
5. Lower `frozenTimePeriodInSecs` in `default/indexes.conf`, which is long only for the 2018 data.

Scores and the limit of 100 are starting points chosen for this demo, not measured values.
