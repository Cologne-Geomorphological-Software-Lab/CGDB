"""ISO 8601 dates and 24-hour times for the English locale (#274).

Django's English locale shows "Nov. 4, 2026, 10:51 a.m." next to the
ISO dates of the forms. These replace its display formats; the input
formats stay Django's, which already accept "2026-11-04".
"""

DATE_FORMAT = "Y-m-d"
DATETIME_FORMAT = "Y-m-d H:i"
TIME_FORMAT = "H:i"
SHORT_DATE_FORMAT = "Y-m-d"
SHORT_DATETIME_FORMAT = "Y-m-d H:i"
