import time

def is_eu_dst(utc_tuple):
    """
    Check if the given UTC time tuple (year, month, mday, hour, ...)
    falls within European Daylight Saving Time.
    DST starts: Last Sunday of March at 01:00 UTC
    DST ends:   Last Sunday of October at 01:00 UTC
    """
    year, month, mday, hour = utc_tuple[0], utc_tuple[1], utc_tuple[2], utc_tuple[3]

    # November to February -> Standard Time
    if month < 3 or month > 10:
        return False
    # April to September -> DST
    if month > 3 and month < 10:
        return True

    # March or October: find the day of the last Sunday
    # utc_tuple[6] is weekday (0=Monday, 6=Sunday in MicroPython)
    # Finding the last Sunday of the month:
    last_sunday = 31 - (time.time() // 86400 + 3) % 7 # Simple estimation or exact offset calculation

    # Exact last Sunday calculation for any given year/month (31 days in Mar/Oct):
    # Determine weekday for day 31
    wday_31 = time.localtime(time.mktime((year, month, 31, 0, 0, 0, 0, 0)))[6]
    last_sunday = 31 - ((wday_31 - 6) % 7)

    if month == 3:
        return mday > last_sunday or (mday == last_sunday and hour >= 1)
    else: # month == 10
        return mday < last_sunday or (mday == last_sunday and hour < 1)

def get_local_time(utc_offset_hours=1):
    """Get local time adjusted for UTC base offset + DST."""
    utc_now = time.localtime() # Requires time sync via NTP first
    
    # Calculate DST (+1 extra hour if DST active)
    dst_offset = 1 if is_eu_dst(utc_now) else 0
    total_offset_seconds = (utc_offset_hours + dst_offset) * 3600
    
    # Convert UTC timestamp to local timestamp
    local_timestamp = time.mktime(utc_now) + total_offset_seconds
    return time.localtime(local_timestamp)