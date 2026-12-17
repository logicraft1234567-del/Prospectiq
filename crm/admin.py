from django.contrib import admin
from .models import ICPProfile, Prospect, ProspectContact, ProspectNote, ProspectTag, FollowUp, ActivityLog
for m in (ICPProfile, Prospect, ProspectContact, ProspectNote, ProspectTag, FollowUp, ActivityLog):
    admin.site.register(m)
