"""How the app writes dates, over Django's en-CA ones: "Dec 24, 2026" for `{{ day }}` and
`{{ day|date }}`, "Dec 24" for `{{ day|date:"MONTH_DAY_FORMAT" }}`. `apps.core.dates` writes the
same in Python."""

DATE_FORMAT = "M j, Y"
DATETIME_FORMAT = "M j, Y, g:i a"
MONTH_DAY_FORMAT = "M j"
SHORT_DATE_FORMAT = "M j, Y"
SHORT_DATETIME_FORMAT = "M j, Y, g:i a"
