from django.db import models
import json
from django.core.management.utils import get_random_secret_key

class FuelStation(models.Model):
    name = models.CharField(max_length=100)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    lat = models.FloatField()
    lon = models.FloatField()
    price = models.FloatField()  # price per gallon
    
    def __str__(self):
        return f"{self.name} - {self.city}, {self.state} (${self.price:.2f})"

    class Meta:
        ordering = ['price']

    @classmethod
    def load_sample_data(cls):
        """Load sample data from JSON file"""
        if cls.objects.exists():
            return
        
        with open('fuel_stations/fuel_prices.json', 'r') as f:
            stations_data = json.load(f)
        
        for station_data in stations_data:
            cls.objects.create(**station_data)
