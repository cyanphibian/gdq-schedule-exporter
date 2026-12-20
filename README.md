# GDQ Schedule ICS Exporter
This Python script does the following high-level actions:
- Output ICS file(s)<sup>1</sup> given the input of a Games Done Quick event schedule (e.g., https://gamesdonequick.com/api/schedule/74).
- Support creation of a Google Calendar calendar. (See sections below regarding manual & automatic calendar creation.)

<sup>1</sup><i>If a list of Fatales names are provided, then a second ICS file with only Fatales runs is created. (This is presently hard-coded for Fatales usage, but could be modified to generically apply to any subset within an event.)</i>

## Usage
1. Install dependencies.
2. <i>[Optional]</i> Populate `fatales_names.txt` (in same directory as `gdq_cal_ecs_exporter.py`) with list of Fatales names for event.
3. Find the event ID of the event schedule you want to export. This can be done by running `python list_events.py` and copying the appropriate event ID.
4. Run script.
    1. <i>[Optional flag]</i> `--loglevel`: change the log level
    2. <i>[Optional flag]</i> `--fatales`: output an additional Frame Fatales-specific calendar
    3. <i>[Optional flag]</i> `--gcal`: enable Google calendar support (requires following **Automatic Google Calendar Creation** steps below before running script)

Append any desired optional flags to this command:
```python gdq_cal_ecs_exporter.py --id {EVENT_ID_HERE}```

The ICS file(s) will be saved to the script's home directory.

If `--gcal` flag was used, #TODO finish this

### Automatic Google Calendar Creation
This script supports automatically adding calendars created from the ICS file(s) to your Google Calendar account. To enable this,
follow the steps from [Google's Documentation](https://developers.google.com/workspace/calendar/api/quickstart/python)
up to the end of the "Authorize credentials for a desktop application" step, and make sure the `credentials.json` file is in the same directory as the script.

If run with the same settings for calendar name and event ID repeatedly, the previously created Google Calendar calendars will be automatically updated. An updated-at timestamp is available on all calendar events.

### Manual Google Calendar Actions
The goal with the ICS file(s) is to create a publicly consumable calendar for the GDQ schedule.

If not utilizing the automated process, then these manual actions must occur:
- [One-time action] Create public calendar
- [Repeated action for each updated ICS file generation] Import ICS file via Google Calendar UI into the appropriate public calendar
