from django.contrib import admin
from .models import IntegrationConfiguration, UserNotification, UserProfile

admin.site.register(UserProfile)
admin.site.register(UserNotification)


@admin.register(IntegrationConfiguration)
class IntegrationAdmin(admin.ModelAdmin):
    exclude = ("api_key_encrypted",)
    list_display = ("user", "provider", "status", "last_validated_at")
