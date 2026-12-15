"""HTTP layer. Views stay thin: validation and serialisation only."""

from rest_framework.response import Response
from rest_framework.views import APIView


class HealthView(APIView):
    """Liveness probe. Makes no external calls and reveals no configuration."""

    def get(self, request):
        return Response({"status": "ok", "service": "routeguard-api"})
