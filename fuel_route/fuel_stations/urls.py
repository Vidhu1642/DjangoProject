from django.urls import path
from .views import FuelRouteAPIView, index, LoadSampleDataView

urlpatterns = [
    path('', index, name='index'),
    path('route/fuel-optimal/', FuelRouteAPIView.as_view(), name='fuel_route'),
    path('load-sample-data/', LoadSampleDataView.as_view(), name='load_sample_data'),
]
