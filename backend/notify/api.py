"""Notification centre + email preference API (always the signed-in user's own rows)."""
import datetime as dt

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import services
from .models import Notification, Preference


def _row(n):
    return {'id': str(n.id), 'category': n.category, 'severity': n.severity, 'title': n.title, 'body': n.body, 'link': n.link,
            'createdAt': n.created_at, 'read': bool(n.read_at), 'resolved': bool(n.resolved_at), 'emailed': bool(n.emailed_at)}


@api_view(['GET'])
def listing(request):
    """GET /notifications?tab=all|unread|approval|alert&limit= — syncs first so new tasks show at once."""
    services.sync(request.user)
    tab, limit = request.query_params.get('tab', 'all'), min(int(request.query_params.get('limit', 30) or 30), 200)
    qs = Notification.objects.filter(user=request.user, cleared_at__isnull=True)
    open_ = Q(resolved_at__isnull=True)
    if tab == 'unread': qs = qs.filter(read_at__isnull=True).filter(open_)
    elif tab == 'approval': qs = qs.filter(category__in=['approval', 'reminder', 'task']).filter(open_)
    elif tab == 'alert': qs = qs.filter(category__in=['alert', 'helpdesk'])
    base = Notification.objects.filter(user=request.user, resolved_at__isnull=True, cleared_at__isnull=True)
    return Response({'items': [_row(n) for n in qs[:limit]],
                     'unread': base.filter(read_at__isnull=True).count(),
                     'counts': {'approval': base.filter(category='approval').count(), 'reminder': base.filter(category='reminder').count(),
                                'alert': base.filter(category__in=['alert', 'helpdesk'], read_at__isnull=True).count()}})


@api_view(['POST'])
def mark_read(request):
    """POST /notifications/read {ids:[…]} or {all:true}; {unread:true} marks them unread again."""
    qs = Notification.objects.filter(user=request.user)
    if not request.data.get('all'):
        ids = request.data.get('ids') or []
        if not isinstance(ids, list) or not ids: raise ValidationError({'ids': 'Give ids or all=true.'})
        qs = qs.filter(pk__in=ids)
    n = qs.update(read_at=None if request.data.get('unread') else timezone.now())
    return Response({'updated': n})


@api_view(['POST'])
def clear(request):
    """POST /notifications/clear {ids:[…]} or {all:true} — removes them from the bell (also marks read)."""
    qs = Notification.objects.filter(user=request.user, cleared_at__isnull=True)
    if not request.data.get('all'):
        ids = request.data.get('ids') or []
        if not isinstance(ids, list) or not ids: raise ValidationError({'ids': 'Give ids or all=true.'})
        qs = qs.filter(pk__in=ids)
    now = timezone.now()
    n = qs.update(cleared_at=now)
    Notification.objects.filter(user=request.user, cleared_at=now, read_at__isnull=True).update(read_at=now)
    return Response({'cleared': n})


class PrefSerializer(serializers.ModelSerializer):
    emailEnabled = serializers.BooleanField(source='email_enabled')
    emailApprovals = serializers.BooleanField(source='email_approvals')
    emailReminders = serializers.BooleanField(source='email_reminders')
    emailAlerts = serializers.BooleanField(source='email_alerts')
    emailDigest = serializers.BooleanField(source='email_digest')
    reminderEveryHours = serializers.ChoiceField(source='reminder_every_hours', choices=Preference.REMINDER_CHOICES)
    digestTime = serializers.TimeField(source='digest_time', format='%H:%M')
    digestDays = serializers.CharField(source='digest_days', max_length=7, allow_blank=True)
    quietStart = serializers.TimeField(source='quiet_start', format='%H:%M', allow_null=True)
    quietEnd = serializers.TimeField(source='quiet_end', format='%H:%M', allow_null=True)

    class Meta:
        model = Preference
        fields = ['emailEnabled', 'emailApprovals', 'emailReminders', 'emailAlerts', 'emailDigest', 'reminderEveryHours', 'digestTime', 'digestDays', 'quietStart', 'quietEnd']

    def validate_digestDays(self, v):
        if any(c not in '0123456' for c in v) or len(set(v)) != len(v): raise serializers.ValidationError('Use day numbers 0 (Mon) – 6 (Sun), each once.')
        return ''.join(sorted(v))

    def validate(self, a):
        if bool(a.get('quiet_start')) != bool(a.get('quiet_end')): raise serializers.ValidationError({'quietEnd': 'Set both quiet-hour times, or neither.'})
        return a


@api_view(['GET', 'PUT'])
def preferences(request):
    p = services.prefs(request.user)
    if request.method == 'PUT':
        s = PrefSerializer(p, data=request.data); s.is_valid(raise_exception=True); s.save()
        from core.models import AuditEvent
        AuditEvent.objects.create(org_id=request.user.org_id, actor=request.user, action='notify.preferences', object_type='notify.preference', object_id=str(p.pk), data=s.data)
    return Response({**PrefSerializer(p).data, 'email': request.user.email or '', 'mailable': services.mailable(request.user), 'reminderChoices': list(Preference.REMINDER_CHOICES),
                     'quietNow': services.in_quiet(p), 'lastDigestOn': p.last_digest_on})


@api_view(['POST'])
def test_email(request):
    """Sends the user's own digest now so they can see exactly what the emails look like."""
    if not services.mailable(request.user): raise ValidationError({'email': 'Your profile has no real email address (demo / reserved domains are never mailed). Add it in My profile first.'})
    services.sync(request.user)
    services.digest(request.user, force=True)
    return Response({'sentTo': request.user.email})
