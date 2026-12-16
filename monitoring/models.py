from django.db import models


class MonitoringSession(models.Model):
    class Status(models.TextChoices):
        UPLOADED = "uploaded"
        PROCESSING = "processing"
        COMPLETED = "completed"
        FAILED = "failed"

    session_name = models.CharField(max_length=120, blank=True)
    uploaded_video = models.FileField(upload_to="uploads/%Y%m%d/")
    original_filename = models.CharField(max_length=255, blank=True)
    annotated_video = models.CharField(max_length=500, blank=True)  # path relative to MEDIA_ROOT
    drop_factor = models.FloatField(null=True, blank=True)
    target_drops_per_minute = models.FloatField(null=True, blank=True)
    tolerance_percent = models.FloatField(default=10.0)
    no_flow_seconds = models.FloatField(default=5.0)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UPLOADED)
    progress = models.FloatField(default=0.0)
    stage = models.CharField(max_length=40, blank=True)
    error = models.TextField(blank=True)

    fps = models.FloatField(null=True, blank=True)
    frame_count = models.IntegerField(null=True, blank=True)
    duration_s = models.FloatField(null=True, blank=True)
    width = models.IntegerField(null=True, blank=True)
    height = models.IntegerField(null=True, blank=True)

    summary = models.JSONField(default=dict, blank=True)   # analysis without per-frame data

    human_count = models.IntegerField(null=True, blank=True)
    human_tap_times = models.JSONField(default=list, blank=True)
    human_playback_rate = models.FloatField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"#{self.pk} {self.session_name or self.original_filename}"


class Measurement(models.Model):
    """Time series sample (every 0.25 s of video)."""
    session = models.ForeignKey(MonitoringSession, on_delete=models.CASCADE, related_name="measurements")
    timestamp_seconds = models.FloatField()
    total_drops = models.IntegerField()
    drops_per_minute = models.FloatField(null=True, blank=True)
    estimated_ml_per_hour = models.FloatField(null=True, blank=True)
    relative_liquid_height = models.FloatField(null=True, blank=True)
    quality_status = models.CharField(max_length=20)
    visibility_score = models.FloatField(default=0.0)

    class Meta:
        ordering = ["timestamp_seconds"]


class DropEvent(models.Model):
    session = models.ForeignKey(MonitoringSession, on_delete=models.CASCADE, related_name="drop_events")
    event_number = models.IntegerField()
    event_timestamp = models.FloatField()
    frame = models.IntegerField()
    track_id = models.IntegerField()

    class Meta:
        ordering = ["event_timestamp"]


class Alert(models.Model):
    session = models.ForeignKey(MonitoringSession, on_delete=models.CASCADE, related_name="alerts")
    alert_type = models.CharField(max_length=40)
    message = models.TextField()
    start_seconds = models.FloatField(default=0.0)
    end_seconds = models.FloatField(default=0.0)
    evidence = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    acknowledged = models.BooleanField(default=False)

    class Meta:
        ordering = ["start_seconds"]
