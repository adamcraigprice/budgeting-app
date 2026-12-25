"""JSON for the chart endpoints. Amounts go out as strings ("180.00"), so no float ever holds
money; the browser turns them into numbers only to draw them."""

from rest_framework import serializers


def amount():
    return serializers.DecimalField(max_digits=None, decimal_places=2)


def amounts():
    return serializers.ListField(child=amount())


class MonthlySerializer(serializers.Serializer):
    months = serializers.SerializerMethodField()
    labels = serializers.SerializerMethodField()
    unconverted = serializers.IntegerField()

    def get_months(self, obj):
        return [f"{span.start:%Y-%m}" for span in obj.spans]

    def get_labels(self, obj):
        return [f"{span.start:%b %Y}" for span in obj.spans]


class SliceSerializer(serializers.Serializer):
    name = serializers.CharField()
    color = serializers.CharField()
    amount = amount()
    share = serializers.DecimalField(max_digits=4, decimal_places=1)
    url = serializers.CharField()


class CategoryBreakdownSerializer(serializers.Serializer):
    month = serializers.SerializerMethodField()
    label = serializers.CharField(source="span.label")
    total = amount()
    slices = SliceSerializer(many=True)
    unconverted = serializers.IntegerField()

    def get_month(self, obj):
        return f"{obj.span.start:%Y-%m}"


class SeriesSerializer(serializers.Serializer):
    name = serializers.CharField()
    color = serializers.CharField()
    amounts = amounts()


class SpendingOverTimeSerializer(MonthlySerializer):
    series = SeriesSerializer(many=True)


class IncomeExpensesSerializer(MonthlySerializer):
    income = amounts()
    expenses = amounts()
    net = amounts()


class NetWorthSerializer(MonthlySerializer):
    # A month before the first balance has no net worth: null, so the line has a gap.
    net_worth = serializers.ListField(child=amount())
    series = SeriesSerializer(many=True)


class PartSerializer(serializers.Serializer):
    name = serializers.CharField()
    color = serializers.CharField()
    amount = amount()
    share = serializers.DecimalField(max_digits=4, decimal_places=1)


class AllocationSerializer(serializers.Serializer):
    day = serializers.DateField()
    total = amount()
    parts = PartSerializer(many=True)
    unconverted = serializers.IntegerField()


class ChangeSerializer(serializers.Serializer):
    name = serializers.CharField()
    color = serializers.CharField()
    this_month = amount()
    last_month = amount()
    change = amount()


class MonthOverMonthSerializer(serializers.Serializer):
    month = serializers.SerializerMethodField()
    label = serializers.CharField(source="span.label")
    previous_label = serializers.CharField(source="previous.label")
    rows = ChangeSerializer(many=True)
    unconverted = serializers.IntegerField()

    def get_month(self, obj):
        return f"{obj.span.start:%Y-%m}"


class WeekOverWeekSerializer(serializers.Serializer):
    weeks = serializers.SerializerMethodField()
    labels = serializers.ListField(child=serializers.CharField())
    amounts = amounts()
    average = amount()
    partial = serializers.BooleanField()
    unconverted = serializers.IntegerField()

    def get_weeks(self, obj):
        return [span.start.isoformat() for span in obj.spans]


class SavingsRateSerializer(MonthlySerializer):
    income = amounts()
    saved = amounts()
    # Percent to one decimal place; null for a month with no income, so the line has a gap.
    rates = serializers.ListField(
        child=serializers.DecimalField(max_digits=None, decimal_places=1, allow_null=True)
    )


class MerchantSerializer(serializers.Serializer):
    name = serializers.CharField()
    amount = amount()
    purchases = serializers.IntegerField()
    share = serializers.DecimalField(max_digits=4, decimal_places=1)
    url = serializers.CharField()


class TopMerchantsSerializer(serializers.Serializer):
    month = serializers.SerializerMethodField()
    label = serializers.CharField(source="span.label")
    total = amount()
    merchants = MerchantSerializer(many=True)
    unconverted = serializers.IntegerField()

    def get_month(self, obj):
        return f"{obj.span.start:%Y-%m}"


class ProjectionSerializer(serializers.Serializer):
    month = serializers.SerializerMethodField()
    labels = serializers.ListField(child=serializers.CharField())
    # Spending to date each day; null where that line doesn't reach.
    actual = serializers.ListField(child=amount())
    projected = serializers.ListField(child=amount())
    spent = amount()
    total = amount()
    planned = amount()
    is_current = serializers.BooleanField()
    ready = serializers.BooleanField()  # false: too little history for the projected line
    unconverted = serializers.IntegerField()

    def get_month(self, obj):
        return f"{obj.span.start:%Y-%m}"
