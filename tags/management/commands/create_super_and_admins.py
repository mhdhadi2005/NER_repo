from django.core.management.base import BaseCommand
from tags.models import SuperAdmin, Admin


class Command(BaseCommand):
    help = 'Create a SuperAdmin and six Admins under it (if not already present)'

    def add_arguments(self, parser):
        parser.add_argument('--super-username', type=str, default='superadmin')
        parser.add_argument('--super-password', type=str, default='superpass')
        parser.add_argument('--admin-password', type=str, default='adminpass')

    def handle(self, *args, **options):
        suser = options['super_username']
        spass = options['super_password']
        apass = options['admin_password']

        super_obj, created = SuperAdmin.objects.get_or_create(username=suser, defaults={'password': spass})
        if created:
            self.stdout.write(self.style.SUCCESS(f'Created SuperAdmin "{suser}"'))
        else:
            self.stdout.write(self.style.NOTICE(f'SuperAdmin "{suser}" already exists'))

        # Create six admins under the super admin
        created_any = False
        for i in range(1, 7):
            uname = f'admin{i}'
            admin_obj, acreated = Admin.objects.get_or_create(username=uname, defaults={'password': apass, 'super_admin': super_obj})
            if acreated:
                created_any = True
                self.stdout.write(self.style.SUCCESS(f'Created Admin "{uname}" under {suser}'))
            else:
                # Ensure association
                if admin_obj.super_admin_id != super_obj.id:
                    admin_obj.super_admin = super_obj
                    admin_obj.password = admin_obj.password or apass
                    admin_obj.save()
                    self.stdout.write(self.style.SUCCESS(f'Linked existing Admin "{uname}" to {suser}'))
                else:
                    self.stdout.write(self.style.NOTICE(f'Admin "{uname}" already exists and linked'))

        if not created_any:
            self.stdout.write(self.style.NOTICE('No new admins were created.'))
