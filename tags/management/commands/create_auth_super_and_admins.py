from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from tags.models import AdminProfile

User = get_user_model()


class Command(BaseCommand):
    help = 'Create a Django superuser and six staff admin users, and link them via AdminProfile.'

    def add_arguments(self, parser):
        parser.add_argument('--super-username', type=str, default='superadmin')
        parser.add_argument('--super-password', type=str, default='superpass')
        parser.add_argument('--admin-password', type=str, default='adminpass')

    def handle(self, *args, **options):
        suser = options['super_username']
        spass = options['super_password']
        apass = options['admin_password']

        # Create groups
        super_group, _ = Group.objects.get_or_create(name='SuperAdmins')
        admin_group, _ = Group.objects.get_or_create(name='Admins')

        existing_superusers = User.objects.filter(is_superuser=True).exclude(username=suser)
        if existing_superusers.exists():
            names = ', '.join(existing_superusers.values_list('username', flat=True))
            raise CommandError(
                f'Only one super admin is allowed. Demote or remove existing superuser(s): {names}'
            )

        # Create or update superuser
        super_obj = None
        if User.objects.filter(username=suser).exists():
            super_obj = User.objects.get(username=suser)
            if not super_obj.is_superuser:
                super_obj.is_superuser = True
                super_obj.is_staff = True
                super_obj.set_password(spass)
                super_obj.save()
                self.stdout.write(self.style.SUCCESS(f'Updated existing user "{suser}" to superuser'))
            else:
                self.stdout.write(self.style.NOTICE(f'Superuser "{suser}" already exists'))
        else:
            # create_superuser may require different args depending on custom user model
            try:
                super_obj = User.objects.create_superuser(username=suser, email='', password=spass)
            except TypeError:
                # fallback: create user then set flags
                super_obj = User.objects.create_user(username=suser, password=spass)
                super_obj.is_staff = True
                super_obj.is_superuser = True
                super_obj.save()
            self.stdout.write(self.style.SUCCESS(f'Created superuser "{suser}"'))

        # Ensure superuser is in SuperAdmins group
        super_obj.groups.add(super_group)

        # Create six admin users and AdminProfile linking to superuser
        for i in range(1, 7):
            uname = f'admin{i}'
            if User.objects.filter(username=uname).exists():
                user = User.objects.get(username=uname)
                created = False
                # ensure staff flag
                if user.is_superuser:
                    raise CommandError(f'Admin user "{uname}" cannot be a superuser.')
                if not user.is_staff:
                    user.is_staff = True
                    user.set_password(apass)
                    user.save()
                    self.stdout.write(self.style.SUCCESS(f'Updated existing user "{uname}" to staff'))
                else:
                    self.stdout.write(self.style.NOTICE(f'User "{uname}" already exists'))
            else:
                user = User.objects.create_user(username=uname, password=apass)
                user.is_staff = True
                user.save()
                created = True
                self.stdout.write(self.style.SUCCESS(f'Created admin user "{uname}"'))

            user.groups.add(admin_group)

            # Create or update profile
            profile, pcreated = AdminProfile.objects.get_or_create(user=user, defaults={'super_admin': super_obj})
            if not pcreated and profile.super_admin_id != super_obj.id:
                profile.super_admin = super_obj
                profile.save()
                self.stdout.write(self.style.SUCCESS(f'Linked existing profile for "{uname}" to superuser "{suser}"'))

        self.stdout.write(self.style.SUCCESS('Bootstrap complete.'))
