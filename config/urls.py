from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from products.views import short_link
from jobs.views import session_status

urlpatterns = [
    path('admin/', admin.site.urls),
    path('session/status/', session_status, name='session_status'),   # idle-logout timer
    path('p/<str:code>/', short_link, name='product_short'),   # short share link
    path('', include('accounts.urls')),
    path('categories/', include('categories.urls')),
    path('products/', include('products.urls')),
    path('cart/', include('cart.urls')),
    path('orders/',include('orders.urls')),
    path('audit/', include('audit.urls')),
]

# Show uploaded images (category images) while DEBUG = True
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
