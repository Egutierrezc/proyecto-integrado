from django.urls import path

from . import views


urlpatterns = [
    path('', views.mantenedor, name='calificaciones'),
    path('calcular/', views.calcular_factores, name='calcular_factores'),
    path('ingresar/', views.ingresar_calificacion, name='ingresar_calificacion'),
    path('<int:pk>/detalle/', views.detalle_calificacion, name='detalle_calificacion'),
    path('<int:pk>/modificar/', views.modificar_calificacion, name='modificar_calificacion'),
    path('<int:pk>/eliminar/', views.eliminar_calificacion, name='eliminar_calificacion'),
]