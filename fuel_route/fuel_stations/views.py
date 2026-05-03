from django.shortcuts import render
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
import requests
from math import radians, sin, cos, sqrt, atan2
from .models import FuelStation
from .serializers import FuelStationSerializer
from rest_framework.views import APIView
from rest_framework.response import Response
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator

@method_decorator(csrf_exempt, name='dispatch')
class LoadSampleDataView(APIView):
    def post(self, request):
        FuelStation.load_sample_data()
        return Response({
            'success': True, 
            'count': FuelStation.objects.count()
        })

def index(request):
    """Root index page with API documentation."""
    context = {
        'stations_count': FuelStation.objects.count(),
    }
    return render(request, 'fuel_stations/index.html', context)

class FuelRouteAPIView(APIView):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.mpg = 10
        self.max_range_miles = 500
    OSRM_BASE = "http://router.project-osrm.org/route/v1/driving/"

    def haversine_distance(self, lat1, lon1, lat2, lon2):
        """Calculate distance between two points using Haversine formula (in miles)"""
        R = 3958.8

        lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])

        dlat = lat2 - lat1
        dlon = lon2 - lon1

        a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
        c = 2 * atan2(sqrt(a), sqrt(1-a))

        return R * c


    def geocode_location(self, location):
        """Simple geocoding using Nominatim (OpenStreetMap) - rate limited"""
        try:
            url = f"https://nominatim.openstreetmap.org/search"
            params = {
                'q': location,
                'format': 'json',
                'limit': 1,
                'countrycodes': 'us'
            }
            headers = {'User-Agent': 'FuelRouteAPI/1.0'}
            response = requests.get(url, params=params, headers=headers, timeout=5)
            data = response.json()
            if data:
                return float(data[0]['lat']), float(data[0]['lon'])
        except:
            pass
        
        return None, None

    def get_route_from_osrm(self, start_coords, end_coords):
        """Get route using OSRM"""
        lon1, lat1 = start_coords
        lon2, lat2 = end_coords

        url = f"{self.OSRM_BASE}{lon1},{lat1};{lon2},{lat2}?overview=full&amp;geometries=geojson"
        try:
            headers = {'User-Agent': 'FuelRouteAPI/1.0'}
            response = requests.get(url, headers=headers, timeout=10)
            data = response.json()
            if data.get('code') == 'Ok' and 'routes' in data:
                route = data['routes'][0]
                distance_miles = route['distance'] * 0.000621371
                geometry = route['geometry']['coordinates']
                bbox = data.get('bbox', [lon2, lat1, lon2, lat2])
                return {
                    'distance_miles': distance_miles,
                    'geometry': geometry,
                    'bbox': bbox
                }
        except:
            pass
        
        # Mock fallback - straight line approximation
        distance_miles = self.haversine_distance(lat1, lon1, lat2, lon2) * 1.2  # Road factor
        num_points = 50
        geometry = [[lon1 + (lon2 - lon1) * (i/num_points), lat1 + (lat2 - lat1) * (i/num_points)] for i in range(num_points + 1)]
        bbox = [min(lon1, lon2), min(lat1, lat2), max(lon1, lon2), max(lat1, lat2)]
        return {
            'distance_miles': distance_miles,
            'geometry': geometry,
            'bbox': bbox
        }

    def find_optimal_fuel_stops(self, start_coords, end_coords, total_distance, route_geometry):
        """Find optimal fuel stops ALONG the route (projected onto polyline)"""
        fuel_stations = FuelStation.objects.all()
        stops = []
        current_pos = start_coords
        current_distance = 0
        route_coords = route_geometry  # [[lon, lat], ...]

        while current_distance < total_distance - 50:  # Leave buffer
            candidates = []
            for station in fuel_stations:
                # Simple route proximity check
                min_dist_to_route = min(self.haversine_distance(station.lat, station.lon, lat, lon) for lon, lat in route_coords)
                if min_dist_to_route > 20:  # Within 20 miles of route
                    continue
                dist_from_current = self.haversine_distance(
                    current_pos[1], current_pos[0], 
                    station.lat, station.lon
                )
                if 50 < dist_from_current <= self.MAX_RANGE_MILES:
                    candidates.append((station, dist_from_current))

            if not candidates:
                break

            candidates.sort(key=lambda x: (x[0].price, x[1]))  # Cheapest closest
            best_station, dist_to_station = candidates[0]

            stops.append({
                'station': FuelStationSerializer(best_station).data,
                'miles_from_start': round(current_distance + dist_to_station, 1),
                'price': best_station.price
            })

            current_pos = (best_station.lon, best_station.lat)
            current_distance += dist_to_station
            if len(stops) >= 5:  # Max 5 stops
                break

        return stops

    @method_decorator(csrf_exempt, name='dispatch')
    def post(self, request):
        start_location = request.data.get("start")
        end_location = request.data.get("end")
        self.mpg = float(request.data.get("mpg", 10))
        tank_size = float(request.data.get("tank_size", 15))
        self.max_range_miles = tank_size * self.mpg

        if not start_location or not end_location:
            return Response({"error": "start and end locations required"}, status=status.HTTP_400_BAD_REQUEST)

        start_coords = self.geocode_location(start_location)
        end_coords = self.geocode_location(end_location)

        if not start_coords or not end_coords:
            return Response({"error": "Could not geocode locations. Use city names like 'Los Angeles, CA'"}, 
                          status=status.HTTP_400_BAD_REQUEST)

        route_data = self.get_route_from_osrm(start_coords, end_coords)
        if not route_data:
            return Response({"error": "Routing service unavailable. Try again later."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        fuel_stops = self.find_optimal_fuel_stops(start_coords, end_coords, route_data['distance_miles'], route_data['geometry'])

        # Calculate precise cost per segment
        total_cost = 0
        prev_pos = start_coords
        prev_dist = 0
        for stop in fuel_stops:
            segment_dist = stop['miles_from_start'] - prev_dist
            total_cost += (segment_dist / self.mpg) * stop['price']
            prev_dist = stop['miles_from_start']
            prev_pos = (stop['station']['lon'], stop['station']['lat'])
        # Final segment to end
        final_dist = route_data['distance_miles'] - prev_dist
        if final_dist > 0:
            last_price = fuel_stops[-1]['price'] if fuel_stops else 3.5
            total_cost += (final_dist / self.mpg) * last_price
        total_gallons = route_data['distance_miles'] / self.mpg

        return Response({
            "success": True,
            "route": {
                "distance_miles": round(route_data['distance_miles'], 2),
                "geometry": route_data['geometry'][:10] + [[route_data['geometry'][-1][0], route_data['geometry'][-1][1]]],
                "bbox": route_data['bbox']
            },
            "fuel_stops": fuel_stops,
            "total_distance_miles": round(route_data['distance_miles'], 2),
            "total_gallons": round(total_gallons, 2),
            "estimated_total_cost": round(total_cost, 2),
"vehicle_specs": {
                "max_range_miles": self.max_range_miles,
                "mpg": self.mpg
            }
        })
