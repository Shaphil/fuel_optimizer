"""serializers module."""

from rest_framework import serializers


class LocationField(serializers.Field):
    """Accepts either a non-empty 'City, State' string or a [lat, lon] pair."""

    def to_internal_value(self, data):
        if isinstance(data, str):
            cleaned = data.strip()
            if not cleaned:
                raise serializers.ValidationError("Location string cannot be empty.")
            return cleaned

        if isinstance(data, (list, tuple)) and len(data) == 2:
            try:
                lat = float(data[0])
                lon = float(data[1])
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError(
                    "Coordinate pair must contain numeric [lat, lon] values."
                ) from exc

            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                raise serializers.ValidationError(
                    "Latitude must be between -90 and 90, and longitude between -180 and 180."
                )
            return [lat, lon]

        raise serializers.ValidationError(
            "Provide a 'City, State' string or a [lat, lon] coordinate pair."
        )

    def to_representation(self, value):
        return value


class FuelRouteRequestSerializer(serializers.Serializer):
    """Validates fuel optimization request parameters."""

    start = LocationField()
    end = LocationField()
    vehicle_range = serializers.FloatField(
        required=False, default=500.0, min_value=50.0, max_value=2000.0
    )
    threshold = serializers.FloatField(
        required=False, default=0.15, min_value=0.001, max_value=5.0
    )


class FuelRouteResponseSerializer(serializers.Serializer):
    origin = serializers.DictField()
    destination = serializers.DictField()
    route = serializers.DictField()
    summary = serializers.DictField()
    stops = serializers.ListField(child=serializers.DictField())
