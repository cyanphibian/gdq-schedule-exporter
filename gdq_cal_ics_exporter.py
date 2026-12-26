from __future__ import annotations
import argparse
import base64
import logging
import os
import pytz
import requests
import typing

from collections import namedtuple
from datetime import datetime
from icalendar import Event, Calendar
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import Resource, build
from googleapiclient.http import BatchHttpRequest
from googleapiclient.errors import HttpError
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request

if typing.TYPE_CHECKING:
    from googleapiclient._apis.calendar.v3 import EventResource

# enable logging configuration
def parse_args():
    parser = argparse.ArgumentParser(description="GDQ Schedule ICS Exporter")
    parser.add_argument(
        '--loglevel',
        default='INFO',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'],
        help="Set the logging level (default: INFO)"
    )
    parser.add_argument(
        '--id',
        required=False,
        type=int,
        help="The event ID to run for"
    )
    parser.add_argument(
        '--full_cal',
        action='store_true',
        help='Create a full event calendar(default: False)'
    )
    parser.add_argument(
        '--fatales',
        action='store_true',
        help="Create a calendar of all Fatales runs(default: False)"
    )
    parser.add_argument(
        '--gdqmmunity',
        action='store_true',
        help="Create a calendar of all GDQmmunity runs(default: False)"
    )
    parser.add_argument(
        '--gcal',
        action='store_true',
        help='Create google calendars automatically(default: False)'
    )
    return parser.parse_args()

def configure_logging(loglevel):
    logging.basicConfig(level=loglevel, format='%(asctime)s - %(levelname)s - %(message)s')

# Static Globals - do not change
GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/calendar.events.owned",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist",
    "https://www.googleapis.com/auth/calendar.calendars",
    "https://www.googleapis.com/auth/calendar.acls",
]

# event globals — update with each event
# note for names files: no public list — this needs to be ~manually updated~ to include folks in the event
ASA_NAMES_FILE = 'asa.txt'
BAF_NAMES_FILE = 'baf.txt'
FF_NAMES_FILE = 'ff.txt'
GDQUEER_NAMES_FILE = 'gdqueer.txt'
LHS_NAMES_FILE = 'lhs.txt'
HOTFIX_NAMES_FILE = 'hotfix.txt'

# Templates
# general event info
global GDQ_EVENT_ID
GDQ_EVENT_ID: int
global GDQ_EVENT_NAME
GDQ_EVENT_NAME: str = ""
global GDQ_EVENT_YEAR
GDQ_EVENT_YEAR: str = ""
global EVENT_DATA
EVENT_DATA: dict = {}
global EVENT_TIMEZONE
EVENT_TIMEZONE: str = ""
# full cal
global ENABLE_FULL_CAL
ENABLE_FULL_CAL: bool = False
global FULL_GCAL_ID
FULL_GCAL_ID: str = ""
global FULL_GCAL_NAME
FULL_GCAL_NAME: str = ""
global FULL_GCAL_EVENTS
FULL_GCAL_EVENTS: list[EventResource] = []
# GDQmmunity names for filter
global FILTER_NAMES_BY_GDQMMUNITY
FILTER_NAMES_BY_GDQMMUNITY: dict = {}
# cal event name prefix map by GDQmmunity
global EVENT_NAME_PREFIX_MAP
EVENT_NAME_PREFIX_MAP: dict = {}
# Fatales cal
global ENABLE_FF_ONLY_CAL
ENABLE_FF_ONLY_CAL: bool = False
global FF_GCAL_ID
FF_GCAL_ID: str = ""
global FF_GCAL_EVENTS
FF_GCAL_EVENTS: list[EventResource] = []
# GDQmmunity cal
global ENABLE_GDQMMUNITY_ONLY_CAL
ENABLE_GDQMMUNITY_ONLY_CAL: bool = False
global GDQMMUNITY_GCAL_ID
GDQMMUNITY_GCAL_ID: str = ""
global GDQMMUNITY_GCAL_EVENTS
GDQMMUNITY_GCAL_EVENTS: list[EventResource] = []
# gcal automation
global ENABLE_GCAL
ENABLE_GCAL: bool = False

# functions
def read_file_as_list(relative_file_path):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(script_dir, "names", relative_file_path) # assumes file is in same dir as script
    try:
        with open(file_path, 'r') as file:
            return [line.strip() for line in file.readlines()]
    except FileNotFoundError:
        logging.error(f"The file at {relative_file_path} was not found.")
        raise
    except Exception as e:
        logging.error(f"Error reading the file at {relative_file_path}: {e}")
        raise

def get_filter_names_set_lowered(names_filename) -> set:
    filter_names = read_file_as_list(names_filename)
    return {name.lower() for name in filter_names}

def get_schedule() -> list:
    logging.debug("Fetching GDQ event data from API...")
    requests_headers = {
        "User-Agent": "GDQ-Calendar-Export/1.1 <cyanphibian@gmail.com>"
    }
    try:
        response = requests.get(GDQ_EVENT_URL, headers=requests_headers)
        response.raise_for_status()
        logging.debug(f"Successfully fetched schedule. Status Code: {response.status_code}")
        global EVENT_DATA
        EVENT_DATA = response.json()
        schedule_data = EVENT_DATA['schedule']
        logging.debug(f"Sample run from schedule: {schedule_data[1]}")
        return schedule_data
    except requests.exceptions.RequestException as e:
        logging.error(f"Error fetching schedule from GDQ API: {e}")
        raise

def create_google_calendar(service: Resource, gcal_name: str) -> str:
    acl = {
        'scope': {
            'type': 'default'
        },
        'role': 'reader',
    }
    cal = {
        'summary': gcal_name,
        'description': f"Full schedule: https://gamesdonequick.com/schedule/{GDQ_EVENT_ID}",
        'timeZone': EVENT_TIMEZONE
    }
    new_cal = service.calendars().insert(body=cal).execute()
    service.acl().insert(calendarId=new_cal['id'], body=acl).execute()
    logging.info(f"Did not find calendar '{gcal_name}', created one!")
    return new_cal['id']

def fetch_google_calendar(service: Resource, gcal_id: str, gcal_events: list[EventResource]) -> list[EventResource]:
    req = service.events().list(calendarId=gcal_id)
    res = req.execute()
    gcal_events.extend(res['items'])
    if res.get('nextPageToken'):
        req = service.events().list_next(previous_request=req, previous_response=res)
        res = req.execute()
        gcal_events.extend(res['items'])
    return gcal_events

def create_or_fetch_google_calendars(service: Resource, timezone: str):
    global FULL_GCAL_ID
    global FULL_GCAL_EVENTS
    global FF_GCAL_ID
    global FF_GCAL_EVENTS
    global GDQMMUNITY_GCAL_ID
    global GDQMMUNITY_GCAL_EVENTS

    page_token = None
    cal_list = service.calendarList().list(pageToken=page_token).execute()
    for entry in cal_list['items']:
        if not FULL_GCAL_ID and entry['summary'] == FULL_GCAL_NAME:
            print(f"Found full event calendar: {entry['id']}")
            FULL_GCAL_ID = entry['id']
            continue
        elif not FF_GCAL_ID and entry['summary'] == FF_GCAL_NAME:
            print(f"Found Fatales Calendar: {entry['id']}")
            FF_GCAL_ID = entry['id']
            continue
        elif not GDQMMUNITY_GCAL_ID and entry['summary'] == GDQMMUNITY_GCAL_NAME:
            print(f"Found GDQmmunity Calendar: {entry['id']}")
            GDQMMUNITY_GCAL_ID = entry['id']
            continue

    # full schedule gcal
    if ENABLE_FULL_CAL:
        if not FULL_GCAL_ID:
            # create gcal
            FULL_GCAL_ID = create_google_calendar(service, FULL_GCAL_NAME)
        else:
            # fetch events from pre-existing gcal for later update
            FULL_GCAL_EVENTS = fetch_google_calendar(service, FULL_GCAL_ID, FULL_GCAL_EVENTS)

    # Fatales gcal
    if ENABLE_FF_ONLY_CAL:
        if not FF_GCAL_ID:
            FF_GCAL_ID = create_google_calendar(service, FF_GCAL_NAME)
        else:
            FF_GCAL_EVENTS = fetch_google_calendar(service, FF_GCAL_ID, FF_GCAL_EVENTS)

    # GDQmmunity gcal
    if ENABLE_GDQMMUNITY_ONLY_CAL:
        if not GDQMMUNITY_GCAL_ID:
            GDQMMUNITY_GCAL_ID = create_google_calendar(service, GDQMMUNITY_GCAL_NAME)
        else:
            GDQMMUNITY_GCAL_EVENTS = fetch_google_calendar(service, GDQMMUNITY_GCAL_ID, GDQMMUNITY_GCAL_EVENTS)

    page_token = cal_list.get('nextPageToken')

def build_cal_events(schedule_data: list, cal_service: Resource = None, run_filter_type: str = "") -> tuple[Calendar, BatchHttpRequest]:
    enable_filtering = True
    gcal_id = None
    existing_gcal_events = []
    filter_gdqmmunities = []
    filter_names = set()
    match run_filter_type:
        case "FF":
            gcal_id = FF_GCAL_ID
            existing_gcal_events = FF_GCAL_EVENTS
            filter_gdqmmunities.append(run_filter_type)
            filter_names = FILTER_NAMES_BY_GDQMMUNITY[run_filter_type]
        case "GDQmmunity":
            gcal_id = GDQMMUNITY_GCAL_ID
            existing_gcal_events = GDQMMUNITY_GCAL_EVENTS
            # filter for all GDQmmunities
            filter_gdqmmunities.append("ASA")
            filter_gdqmmunities.append("BAF")
            filter_gdqmmunities.append("FF")
            filter_gdqmmunities.append("GDQueer")
            filter_gdqmmunities.append("LHS")
            filter_gdqmmunities.append("Hotfix")
            filter_names = FILTER_NAMES_BY_GDQMMUNITY["ASA"].union(FILTER_NAMES_BY_GDQMMUNITY["BAF"]) \
                                                            .union(FILTER_NAMES_BY_GDQMMUNITY["FF"]) \
                                                            .union(FILTER_NAMES_BY_GDQMMUNITY["GDQueer"]) \
                                                            .union(FILTER_NAMES_BY_GDQMMUNITY["LHS"]) \
                                                            .union(FILTER_NAMES_BY_GDQMMUNITY["Hotfix"])
        case _:
            # run_filter_type is blank or invalid, do not filter schedule
            enable_filtering = False
            gcal_id = FULL_GCAL_ID
            existing_gcal_events = FULL_GCAL_EVENTS
    logging.debug(f"Filtering for {run_filter_type}")

    logging.debug("Starting to process events...")
    last_updated = datetime.now(pytz.timezone(EVENT_TIMEZONE))
    
    Speedrun = namedtuple('Speedrun', ['Game', 'hasFilteredRunner', 'Runners', 'startTime', 'endTime', 'id', 'category', 'console'])
    Runner = namedtuple('Runner', ['Name', 'isFilteredRunner'])

    all_runs = []
    for event in schedule_data:
        logging.debug(f"Begin processing event: {event}")

        if event['type'] == 'interview':
            continue # skip
        runners = [Runner(runner['name'], runner['name'].lower() in filter_names) for runner in event['runners']]
        hasFilteredRunner = any([runner.isFilteredRunner for runner in runners])
        run = Speedrun(event['name'], hasFilteredRunner, runners, event['starttime'], event['endtime'], event['id'], event['category'], event['console'])
        if run.Game == 'Sleep' and ('Tech Crew' in (runner.Name for runner in run.Runners) or 'Faith' in (runner.Name for runner in run.Runners)):
            continue # skip
        all_runs.append(run)

    logging.debug(f"All runs processed: {all_runs}")

    if enable_filtering:
        non_run_names = set(['pre-show', 'finale', 'the checkpoint']) # filter out non-runs too
        all_runs = [run for run in all_runs if run.hasFilteredRunner and run.Game.lower() not in non_run_names]
        logging.debug(f"Runs after {run_filter_type} filter: {all_runs}")

    logging.debug("Starting to create calendar object...")
    calendar = Calendar()

    gcal_batch = None
    if ENABLE_GCAL:
        gcal_batch = cal_service.new_batch_http_request()
        existing_gcal_event_ids = {e['id'] for e in existing_gcal_events}
        all_current_schedule_event_ids = set()

    for run in all_runs:
        event = Event()

        icalUid = '{}||{}||{}'.format(GDQ_EVENT_YEAR, GDQ_EVENT_NAME, run.id) # consistent uid required for updates

        all_runners = [runner.Name for runner in run.Runners]
        eventNamePrefixList = []

        if enable_filtering:
            filteredRunners = [runner.Name for runner in run.Runners if runner.isFilteredRunner]
            hasFilterExcludedRunners = len(all_runners) > len(filteredRunners)
            runner_str_summary = """{}{}""".format('，'.join(filteredRunners), ' & more' if hasFilterExcludedRunners else '')

            filteredRunnersSet = {runner.lower() for runner in filteredRunners}
            for gdqmmunity in filter_gdqmmunities:
                if FILTER_NAMES_BY_GDQMMUNITY[gdqmmunity].intersection(filteredRunnersSet):
                    eventNamePrefixList.append(EVENT_NAME_PREFIX_MAP[gdqmmunity])
                else:
                    logging.debug(f"Debugging event prefix symbols... Filtering for community {gdqmmunity}")
                    logging.debug(f"filteredRunners {filteredRunners}")
                    logging.debug(f"fRS {filteredRunnersSet}")
                    logging.debug(f"comm runners {FILTER_NAMES_BY_GDQMMUNITY[gdqmmunity]}")
        else:
            runner_str_summary = """{}""".format(', '.join(all_runners))
        description = f"Last updated (ET): {last_updated.strftime('%Y-%m-%d %H:%M:%S')}"
        summary = "{}{} with {}".format(
            "".join(eventNamePrefixList),
            run.Game.replace(", ", "，"),
            runner_str_summary
        )
        # note: the above contains a workaround for escape/parsing issues involving comma character: ","
        # note: gcal import is truncating descriptions to ~59 characters (in practice). reducing text in description accordingly

        start_dt = datetime.fromisoformat(run.startTime)
        start_dt = start_dt.astimezone(pytz.utc)
        end_dt = datetime.fromisoformat(run.endTime)
        end_dt = end_dt.astimezone(pytz.utc)

        event.add('summary', summary)
        event.add('description', description)
        event.add('dtstart', start_dt)
        event.add('dtend', end_dt)
        event.add('dtstamp', datetime.now(pytz.utc))
        event.add('uid', icalUid)

        calendar.add_component(event)
        
        if ENABLE_GCAL:
            gcal_event = {
                'status': 'confirmed',
                'transparency': 'transparent',
                'visibility': 'public',
                'start': {},
                'end': {},
            }

            # Google Calendar API only allows event IDs in this character set.
            # Therefore, encode the icalUid with b32Hex to ensure they are identical
            eventId = base64.b32hexencode(bytes(icalUid, 'UTF-8')).decode('UTF-8').replace('=', '').lower()
            all_current_schedule_event_ids.add(eventId)

            gcal_event['summary'] = summary
            gcal_event['description'] = description
            gcal_event['start']['dateTime'] = run.startTime
            gcal_event['end']['dateTime'] = run.endTime
            gcal_event['id'] = eventId

            if eventId in existing_gcal_event_ids:
                # If pre-existing event, use `update()` instead of `insert()` to update the event.
                # Note that we don't check if the event is the exact same content-wise, so we always update
                # even if nothing has changed.
                # While we could also use `patch()`, the google API documentation recommends using `get()` + `update()` instead,
                # as `patch()` consumes 3 quota units, vs just 2 for the get+update.
                # `patch()` would allow us to only send partial updates of changed events, though.
                gcal_batch.add(cal_service.events().update(calendarId=gcal_id, eventId=eventId, body=gcal_event))
            else:
                gcal_batch.add(cal_service.events().insert(calendarId=gcal_id, body=gcal_event))

    if ENABLE_GCAL:
        # TODO: break into its own method
        # find existing events in calendar but not in the current schedule (e.g., run removed from schedule)
        deleted_event_ids = existing_gcal_event_ids.difference(all_current_schedule_event_ids)
        # delete events outside of the current schedule
        for event_id in deleted_event_ids:
            gcal_batch.add(cal_service.events().delete(calendarId=gcal_id, eventId=event_id))

    return calendar, gcal_batch

def create_ics_file(calendar: Calendar, filename_suffix: str = "") -> None:
    file_name = "{}-{}{}.ics".format(GDQ_EVENT_YEAR, GDQ_EVENT_NAME, filename_suffix)
    try:
        with open(file_name, 'w', encoding='utf-8-sig') as f:
            f.write(calendar.to_ical().decode('utf-8-sig'))
        logging.info(f"ICS file has been created successfully: {file_name}")

        # used in some debugging around Google Calendar seemingly requiring a BOM to handle encoding correctly (e.g. avoiding "Pokémon" -> "PokÃ©mon")
        with open(file_name, "rb") as file:
            beginning = file.read(4)
            bom = ""
            # The order of these if-statements is important
            # otherwise UTF32 LE may be detected as UTF16 LE as well
            if beginning == b'\x00\x00\xfe\xff':
                bom = "UTF-32 BE"
            elif beginning == b'\xff\xfe\x00\x00':
                bom = "UTF-32 LE"
            elif beginning[0:3] == b'\xef\xbb\xbf':
                bom = "UTF-8"
            elif beginning[0:2] == b'\xff\xfe':
                bom = "UTF-16 LE"
            elif beginning[0:2] == b'\xfe\xff':
                bom = "UTF-16 BE"
            else:
                bom = "Unknown or no BOM"
            logging.debug(f"BOM check result: {bom}")
    except Exception as e:
        logging.error(f"Error writing to ICS file: {e}")
        raise

def google_login():
    """
        Implements the authentication logic from the following quickstart example:
        https://github.com/googleworkspace/python-samples/blob/main/calendar/quickstart/quickstart.py
    """
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", GOOGLE_SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", GOOGLE_SCOPES)
            creds = flow.run_local_server(port=8081, open_browser=False)

        with open("token.json", "w") as token:
            token.write(creds.to_json())

    return creds


def main():
    global EVENT_DATA
    global EVENT_TIMEZONE
    global GDQ_EVENT_ID
    global GDQ_EVENT_NAME
    global GDQ_EVENT_YEAR
    global GDQ_EVENT_URL
    global FILTER_NAMES_BY_GDQMMUNITY
    global EVENT_NAME_PREFIX_MAP
    global ENABLE_FULL_CAL
    global FULL_GCAL_NAME
    global ENABLE_FF_ONLY_CAL
    global FF_GCAL_NAME
    global ENABLE_GDQMMUNITY_ONLY_CAL
    global GDQMMUNITY_GCAL_NAME
    global ENABLE_GCAL

    args = parse_args()
    configure_logging(args.loglevel)

    ENABLE_FULL_CAL = args.full_cal
    ENABLE_FF_ONLY_CAL = args.fatales
    ENABLE_GDQMMUNITY_ONLY_CAL = args.gdqmmunity
    ENABLE_GCAL = args.gcal
    if not args.id:
        with open("id.txt", "r") as f:
            GDQ_EVENT_ID = int(f.readline())
    else:
        GDQ_EVENT_ID = args.id
    GDQ_EVENT_URL = f'https://gamesdonequick.com/api/schedule/{GDQ_EVENT_ID}'

    try:
        schedule_data = get_schedule()
        # Set timezone, which we will need for events and creating calendars.
        EVENT_TIMEZONE = EVENT_DATA['event']['timezone']
        # Set all the global variables we'll need throughout this script
        event_name_words = [ word for word in EVENT_DATA['event']['name'].split()]
        # Set event name to full event name if it's a Fatales event
        # and force-skip the Fatales-specific calendar (since it's a Fatales event)
        # TODO: same logic for other GDQmmunity events
        if event_name_words[1] == "Fatales":
            GDQ_EVENT_NAME = " ".join(event_name_words[:1])
            ENABLE_FF_ONLY_CAL = False
        # GDQueer events, same as Fatales
        elif event_name_words[2] == "Queer":
            GDQ_EVENT_NAME = "GDQueer"
        elif event_name_words[3] == "Express":
            GDQ_EVENT_NAME = "GDQx"
        else:
            # If a non-Fatales event, use the shortened form of the name.
            # Don't take the last word since that's the year.
            # TODO: similar to 428 comment, not ready for all GDQmmunity events with present logic
            GDQ_EVENT_NAME = "".join([c[0].upper() for c in event_name_words[:-1]])

        # Pad the event year to 4 digits if it's only a 2-digit year
        # Such as the Speedrun Stage @ PAX events, which use 2-digit years
        if len(event_name_words[-1]) == 2:
            GDQ_EVENT_YEAR = str(2000 + int(event_name_words[-1]))
        else:
            GDQ_EVENT_YEAR = event_name_words[-1]

        # Set calendar names based on above
        general_cal_name_base = f'{GDQ_EVENT_NAME} {GDQ_EVENT_YEAR}'
        FULL_GCAL_NAME = f'{general_cal_name_base} Schedule'
        FF_GCAL_NAME = f'{general_cal_name_base} - FF Runs'
        GDQMMUNITY_GCAL_NAME = f'{general_cal_name_base} - Community Runs'

        FILTER_NAMES_BY_GDQMMUNITY["ASA"] = get_filter_names_set_lowered(ASA_NAMES_FILE)
        FILTER_NAMES_BY_GDQMMUNITY["BAF"] = get_filter_names_set_lowered(BAF_NAMES_FILE)
        FILTER_NAMES_BY_GDQMMUNITY["FF"] = get_filter_names_set_lowered(FF_NAMES_FILE)
        FILTER_NAMES_BY_GDQMMUNITY["GDQueer"] = get_filter_names_set_lowered(GDQUEER_NAMES_FILE)
        FILTER_NAMES_BY_GDQMMUNITY["LHS"] = get_filter_names_set_lowered(LHS_NAMES_FILE)
        FILTER_NAMES_BY_GDQMMUNITY["Hotfix"] = get_filter_names_set_lowered(HOTFIX_NAMES_FILE)

        EVENT_NAME_PREFIX_MAP = {
            "ASA": "🔴",
            "BAF": "💚",
            "FF": "🟪",
            "GDQueer": "🔆", # TODO: may change
            "LHS": "🔶",
            "Hotfix": "▶️",
        }

        cal_service = None
        if ENABLE_GCAL:
            creds = google_login()
            cal_service = build("calendar", "v3", credentials=creds)
            create_or_fetch_google_calendars(cal_service, EVENT_TIMEZONE)

        if ENABLE_FULL_CAL:
            logging.info("Starting ICS creation: full event schedule...")
            event_cal, gcal_event_batch = build_cal_events(schedule_data, cal_service)
            create_ics_file(event_cal)
            if ENABLE_GCAL:
                logging.info("Updating Google Calendar calendar: full event schedule...")
                gcal_event_batch.execute()

        if ENABLE_FF_ONLY_CAL:
            logging.info("Starting ICS creation: Fatales runs...")
            fatales_event_cal, fatales_gcal_event_batch = build_cal_events(schedule_data, cal_service, "FF")
            create_ics_file(fatales_event_cal, "-fatales")
            if ENABLE_GCAL:
                logging.info("Updating Google Calendar calendar: Fatales runs...")
                fatales_gcal_event_batch.execute()
        
        if ENABLE_GDQMMUNITY_ONLY_CAL:
            logging.info("Starting ICS creation: GDQmmunity runs...")
            gdqmmunity_event_cal, gdqmmunity_gcal_event_batch = build_cal_events(schedule_data, cal_service, "GDQmmunity")
            create_ics_file(gdqmmunity_event_cal, "-gdqmmunity")
            if ENABLE_GCAL:
                logging.info("Updating Google Calendar calendar: GDQmmunity runs...")
                gdqmmunity_gcal_event_batch.execute()

    except Exception as e:
        logging.error(f"An error occurred: {e}")


if __name__ == "__main__":
    main()
