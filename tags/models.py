from django.db import models
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError


class TagManager(models.Model):
    tags = models.JSONField(default=list)  # Ensures an empty list if not initialized
    tags_med = models.JSONField(default=list)  # Ensures an empty list if not initialized
    tags_fin = models.JSONField(default=list)

    @classmethod
    def get_instance(cls):
        return cls.objects.get_or_create(id=1)[0]  # Try to fetch the existing instance

class Admin(models.Model):
    username = models.CharField(max_length=50)
    password = models.CharField(max_length=128)
    last_login = models.DateTimeField(null=True, blank=True)
    super_admin = models.ForeignKey('SuperAdmin', null=True, blank=True, on_delete=models.CASCADE, related_name='admins')

    def __str__(self):
        return self.username


class SuperAdmin(models.Model):
    username = models.CharField(max_length=50, unique=True)
    password = models.CharField(max_length=128)
    last_login = models.DateTimeField(null=True, blank=True)

    def clean(self):
        if SuperAdmin.objects.exclude(pk=self.pk).exists():
            raise ValidationError('Only one SuperAdmin is allowed.')

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"SuperAdmin: {self.username}"

# Associate existing Admins to a SuperAdmin (optional)
# Add a foreign key field dynamically if migrations are applied

class Annotators(models.Model):
    ID = models.IntegerField(primary_key=True)
    username = models.CharField(max_length=50)
    password = models.CharField(max_length=50)
    last_login = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    general_tagged_count = models.IntegerField(default=0)
    medical_tagged_count = models.IntegerField(default=0)
    financial_tagged_count = models.IntegerField(default=0)

class Validators(models.Model):
    ID = models.AutoField(primary_key=True)
    username = models.CharField(max_length=100, unique=True)
    password = models.CharField(max_length=100)
    
    def __str__(self):
        return self.username
    
    class Meta:
        db_table = 'validators'


# Auth-based profile to replace plain-text Admin usage
User = get_user_model()


class AdminProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='admin_profile')
    # which super admin (auth user) manages this admin
    super_admin = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='admins_under')

    def clean(self):
        if self.super_admin and not self.super_admin.is_superuser:
            raise ValidationError({'super_admin': 'The linked super admin must be a Django superuser.'})
        if self.user_id and self.user.is_superuser:
            raise ValidationError({'user': 'Super admins cannot also be regular admin profiles.'})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"AdminProfile({self.user.username})"
