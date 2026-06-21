from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.models import Group

from .models import TagManager, Annotators, Validators, Admin as AdminModel, SuperAdmin, AdminProfile


User = get_user_model()


def is_super_admin(user):
    return (
        user.is_active
        and user.is_superuser
        and (
            user.username == 'superadmin'
            or user.groups.filter(name='SuperAdmins').exists()
        )
    )


class SuperAdminOnlyAdmin(admin.ModelAdmin):
    def has_module_permission(self, request):
        return is_super_admin(request.user)

    def has_view_permission(self, request, obj=None):
        return is_super_admin(request.user)

    def has_add_permission(self, request):
        return is_super_admin(request.user) and not self.model.objects.exists()

    def has_change_permission(self, request, obj=None):
        return is_super_admin(request.user)

    def has_delete_permission(self, request, obj=None):
        return False


class AdminProfileAdmin(SuperAdminOnlyAdmin):
    list_display = ('user', 'super_admin')
    autocomplete_fields = ('user', 'super_admin')

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'user':
            kwargs['queryset'] = User.objects.filter(is_superuser=False)
        elif db_field.name == 'super_admin':
            kwargs['queryset'] = User.objects.filter(is_superuser=True, groups__name='SuperAdmins')
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class ManagedUserAdmin(DjangoUserAdmin):
    def has_module_permission(self, request):
        return is_super_admin(request.user)

    def has_view_permission(self, request, obj=None):
        return is_super_admin(request.user)

    def has_add_permission(self, request):
        return is_super_admin(request.user)

    def has_change_permission(self, request, obj=None):
        return is_super_admin(request.user)

    def has_delete_permission(self, request, obj=None):
        return is_super_admin(request.user) and obj != request.user

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if is_super_admin(request.user):
            return qs
        return qs.none()


admin.site.unregister(User)
admin.site.register(User, ManagedUserAdmin)

admin.site.register(TagManager)
admin.site.register(Annotators)
admin.site.register(Validators)
admin.site.register(SuperAdmin, SuperAdminOnlyAdmin)
admin.site.register(AdminModel, SuperAdminOnlyAdmin)
admin.site.register(AdminProfile, AdminProfileAdmin)
