"""Constants for Rouvy to Garmin."""

from datetime import timedelta

DOMAIN = "rouvy_garmin"
GARMIN_DOMAIN = "garmin_connect"
BACKUP_DIR = "garmin_activities"
NAME_PREFIX = "ROUVY"
CHECK_INTERVAL = timedelta(minutes=1)
MAX_ATTEMPTS = 3
STATES = ["off", "waiting", "running", "done", "error"]
