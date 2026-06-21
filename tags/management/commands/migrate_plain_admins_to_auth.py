from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from django.db import transaction

from tags.models import Admin, AdminProfile, SuperAdmin


User = get_user_model()


class Command(BaseCommand):
    help = 'Convert plain SuperAdmin/Admin rows into auth users and AdminProfile links.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--default-password',
            default=None,
            help='Password to use when a plain row has an empty password.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be converted without writing changes.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        default_password = options['default_password']
        dry_run = options['dry_run']

        super_group, _ = Group.objects.get_or_create(name='SuperAdmins')
        admin_group, _ = Group.objects.get_or_create(name='Admins')

        existing_superusers = list(User.objects.filter(is_superuser=True).values_list('username', flat=True))
        if SuperAdmin.objects.exists() and len(existing_superusers) > 1:
            self.stdout.write(self.style.WARNING(
                'More than one auth superuser exists. Keep only one before converting plain SuperAdmin rows.'
            ))

        superuser_map = {}
        super_count = 0
        admin_count = 0

        for plain_super in SuperAdmin.objects.order_by('id'):
            password = plain_super.password or default_password
            if not password:
                self.stdout.write(self.style.WARNING(
                    f'Skipping SuperAdmin "{plain_super.username}": no password available.'
                ))
                continue

            if dry_run:
                self.stdout.write(f'Would convert SuperAdmin "{plain_super.username}" to auth superuser.')
                continue

            user, created = User.objects.get_or_create(
                username=plain_super.username,
                defaults={'is_staff': True, 'is_superuser': True},
            )
            user.is_staff = True
            user.is_superuser = True
            user.set_password(password)
            user.save()
            user.groups.add(super_group)
            superuser_map[plain_super.id] = user
            super_count += 1

            action = 'Created' if created else 'Updated'
            self.stdout.write(self.style.SUCCESS(f'{action} auth superuser "{user.username}".'))

        for plain_admin in Admin.objects.order_by('id'):
            password = plain_admin.password or default_password
            if not password:
                self.stdout.write(self.style.WARNING(
                    f'Skipping Admin "{plain_admin.username}": no password available.'
                ))
                continue

            linked_super = None
            if plain_admin.super_admin_id:
                linked_super = superuser_map.get(plain_admin.super_admin_id)
                if linked_super is None and not dry_run:
                    linked_super = User.objects.filter(username=plain_admin.super_admin.username).first()

            if dry_run:
                manager = linked_super.username if linked_super else 'none'
                self.stdout.write(f'Would convert Admin "{plain_admin.username}" with super_admin "{manager}".')
                continue

            user, created = User.objects.get_or_create(
                username=plain_admin.username,
                defaults={'is_staff': True},
            )
            if user.is_superuser:
                self.stdout.write(self.style.WARNING(
                    f'Skipping Admin "{plain_admin.username}": auth user is a superuser.'
                ))
                continue
            user.is_staff = True
            user.set_password(password)
            user.save()
            user.groups.add(admin_group)

            profile, profile_created = AdminProfile.objects.get_or_create(
                user=user,
                defaults={'super_admin': linked_super},
            )
            if not profile_created and profile.super_admin_id != getattr(linked_super, 'id', None):
                profile.super_admin = linked_super
                profile.save()

            admin_count += 1
            action = 'Created' if created else 'Updated'
            self.stdout.write(self.style.SUCCESS(f'{action} auth admin "{user.username}".'))

        if dry_run:
            self.stdout.write(self.style.WARNING('Dry run complete; no rows were changed.'))
            transaction.set_rollback(True)
            return

        self.stdout.write(self.style.SUCCESS(
            f'Converted {super_count} super admin row(s) and {admin_count} admin row(s).'
        ))
