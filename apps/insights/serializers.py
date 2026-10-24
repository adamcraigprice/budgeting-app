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
