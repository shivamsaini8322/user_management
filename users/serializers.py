from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from .models import User, Client, Profile, Project, ProjectAttachment, ProjectTask, TaskComment, LookupValue, TaskAttachment, TaskDeveloperAssignment, SubTask
from django.core.cache import cache
from django.db.models import Q
from django.core.validators import validate_email as django_validate_email
from .models import UserCommunication, UserAddress
import json
import os
from django.db import transaction
from django.utils import timezone
from .utils import check_and_increment_otp_limit

import re
from django.core.exceptions import ValidationError as DjangoValidationError
import difflib
from .permissions import role_of
from django.http import QueryDict
from .access import visible_tl_assignments
from .models import Priority
from .models import Issue


def copy_data(data):
    """File ke saath bhi safe copy."""
    if hasattr(data, 'lists'):
        new = QueryDict(mutable=True)
        for key, values in data.lists():
            new.setlist(key, list(values))
        return new
    return dict(data)
def _plain(value):
    if isinstance(value, QueryDict):
        return value.dict()

    if isinstance(value, dict):
        return dict(value)

    if isinstance(value, list):
        return [_plain(item) for item in value]

    return value


def validate_password_complexity(value):
    if not re.search(r'[A-Z]', value):
        raise DjangoValidationError(
            'Password must contain at least one uppercase letter.', code='password_no_upper')
    if not re.search(r'\d', value):
        raise DjangoValidationError(
            'Password must contain at least one digit.', code='password_no_digit')
    if not re.search(r'[^A-Za-z0-9]', value):
        raise DjangoValidationError(
            'Password must contain at least one special character (e.g. @, #, !).', code='password_no_special')


# ==========================================
NAME_ONLY_PATTERN = re.compile(r"^[A-Za-z][A-Za-z .'-]*$")
GENERAL_TEXT_PATTERN = re.compile(r"^(?=.*[A-Za-z])[A-Za-z0-9 _&.,'/()-]+$")

def validate_letters_only(value, label, required=False):
    """Pure name/place fields: first_name, last_name, nationality, city, emergency contact..."""
    value = (value or '').strip()
    if not value:
        if required:
            raise serializers.ValidationError(f'{label} is required.')
        return value
    if not NAME_ONLY_PATTERN.fullmatch(value):
        raise serializers.ValidationError(f'{label} must contain only letters.')
  
    return value

def validate_general_text(value, label, min_len=2, max_len=255, required=False):
    """Mixed letters+numbers fields: title, company_name..."""
    value = (value or '').strip()
    if not value:
        if required:
            raise serializers.ValidationError(f'{label} is required.')
        return value
    if len(value) < min_len:
        raise serializers.ValidationError(f'{label} must be at least {min_len} characters.')
    if len(value) > max_len:
        raise serializers.ValidationError(f'{label} cannot be more than {max_len} characters.')
    if not GENERAL_TEXT_PATTERN.fullmatch(value):
        raise serializers.ValidationError(f'{label} must contain at least one letter and only valid characters.')
    return value

def validate_description_text(value):
    value = (value or '').strip()
    if not value:
        return value
    if len(value) < 5 or len(value) > 2000:
        raise serializers.ValidationError('Description must be between 5 and 2000 characters.')
    if not any(ch.isalpha() for ch in value):
        raise serializers.ValidationError('Description must contain at least one letter.')
    return value

def validate_digits_only(value, label, exact_len=None, min_len=None, max_len=None, required=False):
    """Pure numeric fields: zip code, phone, emergency contact number..."""
    value = (value or '').strip()
    if not value:
        if required:
            raise serializers.ValidationError(f'{label} is required.')
        return value
    if not value.isdecimal():
        raise serializers.ValidationError(f'{label} must contain only digits.')
    if exact_len and len(value) != exact_len:
        raise serializers.ValidationError(f'{label} must be exactly {exact_len} digits.')
    if min_len and len(value) < min_len:
        raise serializers.ValidationError(f'{label} must be at least {min_len} digits.')
    if max_len and len(value) > max_len:
        raise serializers.ValidationError(f'{label} cannot be more than {max_len} digits.')
    return value

PROFILE_NAME_PATTERN = re.compile(r'^(?=.*[A-Za-z])[A-Za-z0-9 _&.+/()-]+$')
def clean_profile_name(value):
    value = ' '.join(str(value).split())
    if not value:
        raise serializers.ValidationError('Profile name cannot be blank.')
    if len(value) < 2:
        raise serializers.ValidationError('Profile name must be at least 2 characters long.')
    if len(value) > 50:
        raise serializers.ValidationError('Profile name cannot be more than 50 characters.')
    if not PROFILE_NAME_PATTERN.match(value):
        raise serializers.ValidationError(
            "Profile name must contain at least one letter and can use only letters, numbers, "
            "spaces and these symbols: - _ & . + / ( ). Example: 'Team Leader'."
        )
    return value

class SuggestFieldsMixin:
    """Galat field naam par error nahi, 'Did you mean ...' warning deta hai."""

    def to_internal_value(self, data):
        self._warnings = []
        if hasattr(data, 'keys'):
            for key in data.keys():
                if key not in self.fields:
                    close = difflib.get_close_matches(key, list(self.fields), n=1, cutoff=0.6)
                    msg = f"Unknown field '{key}' was ignored."
                    msg += f" Did you mean '{close[0]}'?" if close else " This endpoint does not accept it."
                    self._warnings.append(msg)
        return super().to_internal_value(data)

    def save(self, **kwargs):
        instance = super().save(**kwargs)
        instance._warnings = getattr(self, '_warnings', [])
        return instance

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        warnings = getattr(instance, '_warnings', None)
        if warnings:
            ret['warnings'] = warnings
        return ret


class DynamicProfileField(serializers.SlugRelatedField):
    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, (str, int, float)):
            raise serializers.ValidationError('Profile must be a profile id or a profile name.')

        if isinstance(data, int) or (isinstance(data, str) and data.strip().isdecimal()):
            profile = Profile.objects.filter(pk=int(data)).first()
            if not profile:
                raise serializers.ValidationError(
                    f"Profile with id {data} is not available. You have to create this profile first, then you can use it.")
            return profile

        if not str(data).strip():
            raise serializers.ValidationError('Profile is required.')
        profile_name = clean_profile_name(data)
        profile = Profile.objects.filter(name__iexact=profile_name).first()
        if not profile:
            raise serializers.ValidationError(
                f"Profile '{profile_name}' is not available. You have to create this profile first, then you can use it.")
        return profile

def suggest_value(value, options):
    """Closest match (case-insensitive) ya None."""
    lowered = {str(o).lower(): o for o in options}
    close = difflib.get_close_matches(str(value).lower(), list(lowered), n=1, cutoff=0.6)
    return lowered[close[0]] if close else None


LOOKUP_LABELS = {'project_type': 'project type', 'project_status': 'project status',
                 'task_status': 'task status'}


class LookupField(serializers.SlugRelatedField):
    """Value ko naam se dhundhta hai (case-insensitive). Galat naam par 'Did you mean...' dikhata hai."""

    def __init__(self, category, **kwargs):
        self.category = category
        kwargs['slug_field'] = 'name'
        kwargs['queryset'] = LookupValue.objects.filter(category=category)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if isinstance(data, bool):
            raise serializers.ValidationError('Value must be text or a lookup id, for example "In Progress" or 3.')

        if isinstance(data, int) or (isinstance(data, str) and data.strip().isdecimal()):
            obj = self.get_queryset().filter(pk=int(data)).first()
            if not obj:
                raise serializers.ValidationError(
                    f"No {LOOKUP_LABELS.get(self.category, 'value')} found with id {data} in this category.")
            return obj

        if isinstance(data, float):
            raise serializers.ValidationError(
                f'{data} is not a valid id — decimal numbers are not allowed. '
                f'Use a whole number id (for example 3) or the name as text (for example "In Progress").')

        if not isinstance(data, str):
            raise serializers.ValidationError('Value must be text, for example "In Progress".')
        name = ' '.join(data.split())
        if not name:
            raise serializers.ValidationError('This field cannot be blank.')
        obj = self.get_queryset().filter(name__iexact=name).first()
        if not obj:
            names = list(self.get_queryset().values_list('name', flat=True))
            close = suggest_value(name, names)
             
            msg = f"'{name}' is not a valid {LOOKUP_LABELS.get(self.category, 'value')}."
            if close:
                msg += f" Did you mean '{close}'?"
            msg += f" See all available options: GET /api/lookups/?category={self.category}"
            raise serializers.ValidationError(msg)
        return obj


def default_lookup(category, name='Pending'):
    """Request mein status na ho to ye default value lagegi."""
    return LookupValue.objects.filter(category=category, name=name).first()


class LookupValueSerializer(SuggestFieldsMixin, serializers.ModelSerializer):
    class Meta:
        model = LookupValue
        fields = ['id', 'category', 'name', 'is_default', 'created_at']
        read_only_fields = ['id', 'is_default', 'created_at']
        extra_kwargs = {
            'category': {'required': True, 'error_messages': {'required': 'Category is required.'}},
            'name': {'required': True, 'allow_blank': False,
                     'error_messages': {'required': 'Name is required.'}},
        }

    def validate_category(self, value):
        if self.instance and value != self.instance.category:
            raise serializers.ValidationError('Category cannot be changed.')
        return value

    def validate_name(self, value):
        value = ' '.join(value.split())
        if len(value) < 2 or len(value) > 100:
            raise serializers.ValidationError('Name must be between 2 and 100 characters.')
        if not re.search(r'[A-Za-z]', value):
            raise serializers.ValidationError('Name must contain at least one letter.')
        return value

    def validate(self, attrs):
        category = attrs.get('category', self.instance.category if self.instance else None)
        name = attrs.get('name', self.instance.name if self.instance else None)
        if category and name:
            qs = LookupValue.objects.filter(category=category, name__iexact=name)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError({'name': f"'{name}' already exists in this category."})
        return attrs

MAX_PER_TYPE = 8
CONTACT_TYPES = ('email', 'phone')

COMM_KEYS = {
    'id', 'email', 'phone', 'is_primary',
}

ADDR_KEYS = {
    'id', 'address', 'city', 'state', 'country',
    'zipcode', 'is_primary', 
}

ADDR_REQUIRED = {
    'address': 'Address',
    'city': 'City',
    'state': 'State',
    'country': 'Country',
    'zipcode': 'Zip code'
}

def _err(field, msg):
    raise serializers.ValidationError({field: [msg]})

def normalize_communications(items):
    """Email aur phone ko alag communication records mein convert karta hai."""
    if not isinstance(items, list):
        return items

    out = []

    for item in items:
        if not isinstance(item, dict):
            out.append(item)
            continue

        item = dict(item)
        item.pop('label', None)

        has_email = 'email' in item
        has_phone = 'phone' in item

        # Ek existing ID ko email aur phone dono par apply nahi kar sakte.
        if has_email and has_phone and item.get('id'):
            _err(
                'communications',
                'An existing contact ID can update only one email or phone.'
            )

        if has_email or has_phone:
            common = {
                key: value
                for key, value in item.items()
                if key not in ('email', 'phone', 'contact_type', 'value')
            }

            if has_email:
                out.append({
                    **common,
                    'contact_type': 'email',
                    'value': item['email'],
                })

            if has_phone:
                out.append({
                    **common,
                    'contact_type': 'phone',
                    'value': item['phone'],
                })

        else:
            out.append(item)

    return out

def _item_id(item, field):
    raw = item.get('id')
    if raw in (None, ''):
        return None
    if isinstance(raw, bool) or not str(raw).isdecimal():
        _err(field, 'Invalid id.')
    return int(raw)


def _flag(item, key, field):
    value = item.get(key, False)
    if not isinstance(value, bool):
        _err(field, f'{key} must be true or false.')
    return value


def _clean_value(ctype, value):
    value = str(value or '').strip()

    if ctype == 'email':
        value = value.lower()

        try:
            django_validate_email(value)
        except DjangoValidationError:
            _err(
                'communications',
                'Enter a valid email address.'
            )

    elif ctype == 'phone':
        if not value.isdecimal() or len(value) != 10:
            _err(
                'communications',
                'Phone number must be exactly 10 digits.'
            )

    return value


def clean_communications(items, user=None):
    if not isinstance(items, list):
        _err('communications', 'communications must be a list.')

    rows = []
    seen = set()

    for item in items:
        if not isinstance(item, dict):
            _err('communications', 'Each contact must be an object.')

        extra = set(item) - COMM_KEYS

        if extra:
            _err(
                'communications',
                f"Unknown field: {', '.join(sorted(extra))}."
            )

        has_email = 'email' in item
        has_phone = 'phone' in item

        if has_email == has_phone:
            _err(
                'communications',
                'Each contact must contain either email or phone, not both.'
            )

        ctype = 'email' if has_email else 'phone'
        cid = _item_id(item, 'communications')

        if cid:
            existing = (
                user.communications.filter(
                    pk=cid,
                    is_active=True
                ).first() if user else None
            )

            if not existing:
                _err(
                    'communications',
                    'Contact not found for this user.'
                )

            if ctype == 'email' and not existing.email:
                _err(
                    'communications',
                    'This ID belongs to a phone contact.'
                )

            if ctype == 'phone' and not existing.phone:
                _err(
                    'communications',
                    'This ID belongs to an email contact.'
                )

        value = _clean_value(ctype, item[ctype])

        if (ctype, value) in seen:
            _err(
                'communications',
                f'This {ctype} is repeated in the request.'
            )

        seen.add((ctype, value))

        taken = UserCommunication.objects.filter(
            is_active=True
        )

        if ctype == 'email':
            taken = taken.filter(email__iexact=value)

            other = User.objects.filter(
                email__iexact=value
            )

            if user:
                other = other.exclude(pk=user.pk)

            if other.exists():
                _err(
                    'communications',
                    'This email is already in use.'
                )

        else:
            taken = taken.filter(phone=value)

        if cid:
            taken = taken.exclude(pk=cid)

        if taken.exists():
            message = (
                'This email is already in use.'
                if ctype == 'email'
                else 'This phone number is already in use.'
            )

            _err('communications', message)

        row = {
            'id': cid,
            ctype: value,
        }

        if 'is_primary' in item:
            row['is_primary'] = _flag(
                item,
                'is_primary',
                'communications'
            )

        rows.append(row)

    for ctype in CONTACT_TYPES:
        of_type = [
            row for row in rows
            if ctype in row
        ]

        if sum(
            1 for row in of_type
            if row.get('is_primary') is True
        ) > 1:
            _err(
                'communications',
                f'Only one primary {ctype} is allowed.'
            )

        current = (
            user.communications.filter(
                is_active=True,
                **{f'{ctype}__isnull': False}
            ).count() if user else 0
        )

        added = sum(
            1 for row in of_type
            if not row['id']
        )

        if current + added > MAX_PER_TYPE:
            _err(
                'communications',
                f'You can add at most {MAX_PER_TYPE} '
                f"{'emails' if ctype == 'email' else 'phone numbers'}."
            )

    return rows


def apply_communications(user, rows, actor):
    for row in rows:
        ctype = 'email' if 'email' in row else 'phone'

        if row['id']:
            contact = user.communications.get(
                pk=row['id'],
                is_active=True
            )
        else:
            contact = UserCommunication(user=user)

        setattr(contact, ctype, row[ctype])

        if 'is_primary' in row:
            if row['is_primary'] is True:
                existing_primary = user.communications.filter(
                    is_active=True,
                    is_primary=True,
                    **{f'{ctype}__isnull': False}
                )

                if contact.pk:
                    existing_primary = existing_primary.exclude(
                        pk=contact.pk
                    )

                existing_primary.update(is_primary=False)
                contact.is_primary = True

            else:
                contact.is_primary = False

        contact.save()

    # Update legacy User email and phone fields.
    for ctype in CONTACT_TYPES:
        active = user.communications.filter(
            is_active=True,
            **{f'{ctype}__isnull': False}
        )

        primary = active.filter(
            is_primary=True
        ).first()

        if primary:
            setattr(
                user,
                ctype,
                getattr(primary, ctype)
            )
        else:
            setattr(user, ctype, '')

    user.save(update_fields=['email', 'phone'])



def clean_addresses(items, user=None):
    if not isinstance(items, list):
        _err('addresses', 'addresses must be a list.')

    rows = []
    seen_ids = set()

    field_mapping = {
        'label': 'label',
        'address': 'address_line_1',
        'address_line_1': 'address_line_1',
        'address_line_2': 'address_line_2',
        'city': 'city',
        'state': 'state',
        'country': 'country',
        'nationality': 'nationality',
        'zipcode': 'postal_code',
        'postal_code': 'postal_code',
    }

    allowed_keys = set(field_mapping.keys()) | {'id', 'is_primary'}

    for item in items:
        if not isinstance(item, dict):
            _err('addresses', 'Each address must be an object.')

        extra = set(item.keys()) - allowed_keys

        if extra:
            _err(
                'addresses',
                f"Unknown field: {', '.join(sorted(extra))}."
            )

        aid = _item_id(item, 'addresses')

        if aid and aid in seen_ids:
            _err('addresses', 'Duplicate address ID.')

        if aid:
            seen_ids.add(aid)

            existing = (
                user.addresses.filter(
                    pk=aid,
                    is_active=True
                ).first() if user else None
            )

            if not existing:
                _err('addresses', 'Address not found for this user.')

        values = {}

        for key, model_field in field_mapping.items():
            if key not in item:
                if not aid and key == 'address_line_1':
                    _err('addresses', 'Address line 1 is required.')
                continue

            raw = str(item[key] or '').strip()

            if key in ('address', 'address_line_1') and not raw:
                _err('addresses', 'Address line 1 cannot be blank.')

            if key in ('city', 'state', 'country') and raw:
                raw = validate_letters_only(raw, key.capitalize())

            if key in ('zipcode', 'postal_code') and raw:
                raw = validate_digits_only(
                    raw, 'Zip code', exact_len=6
                )

            if key in ('address', 'address_line_1') and len(raw) > 255:
                _err(
                    'addresses',
                    'Address cannot be more than 255 characters.'
                )

            values[model_field] = raw or None

        row = {
            'id': aid,
            'values': values,
        }

        if 'is_primary' in item:
            row['is_primary'] = _flag(
                item, 'is_primary', 'addresses'
            )

        rows.append(row)

    if sum(
        1 for row in rows
        if row.get('is_primary') is True
    ) > 1:
        _err('addresses', 'Only one primary address is allowed.')

    current = (
        user.addresses.filter(is_active=True).count()
        if user else 0
    )

    added = sum(1 for row in rows if not row['id'])

    if current + added > MAX_PER_TYPE:
        _err(
            'addresses',
            f'You can add at most {MAX_PER_TYPE} addresses.'
        )

    return rows



def apply_addresses(user, rows, actor):
    for row in rows:

        if row['id']:
            addr = user.addresses.get(
                pk=row['id'],
                is_active=True
            )
        else:
            addr = UserAddress(user=user)

        for key, value in row['values'].items():
            setattr(addr, key, value)

        if row.get('is_primary') is True:
            existing_primary = user.addresses.filter(
                is_active=True,
                is_primary=True
            )

            if addr.pk:
                existing_primary = existing_primary.exclude(
                    pk=addr.pk
                )

            existing_primary.update(is_primary=False)
            addr.is_primary = True

        elif row.get('is_primary') is False:
            addr.is_primary = False

        addr.save()

    # If no primary remains, promote the first active address.
    active = user.addresses.filter(is_active=True)

    if active.exists() and not active.filter(
        is_primary=True
    ).exists():
        first = active.order_by('id').first()

        first.is_primary = True
        first.save(update_fields=['is_primary'])







class UserSerializer(SuggestFieldsMixin, serializers.ModelSerializer):
    communications = serializers.ListField(
        child=serializers.DictField(),
        required=False,
        write_only=True
    )

    addresses = serializers.ListField(
        child=serializers.DictField(),
        required=False,
        write_only=True
    )

    profiles = DynamicProfileField(
        slug_field='name',
        queryset=Profile.objects.all(),
        required=False,
        allow_null=True
    )

    created_by = serializers.SerializerMethodField()
    modified_by = serializers.SerializerMethodField()
    deleted_by = serializers.SerializerMethodField()
    restored_by = serializers.SerializerMethodField()

    remove_image = serializers.BooleanField(
        write_only=True,
        required=False
    )

    class Meta:
        model = User

        fields = [
            'id', 'first_name', 'last_name', 'email', 'username',
            'profiles', 'date_of_birth', 'gender', 'nationality',
            'image', 'blood_group', 'phone', 'remove_image',
            'emergency_contact_name', 'emergency_contact_number',
            'emergency_contact_relationship', 'status', 'company_name',
            'created_at', 'created_by', 'modified_at', 'modified_by',
            'deleted_at', 'deleted_by', 'restored_at', 'restored_by',
            'communications', 'addresses',
        ]

        read_only_fields = [
            'id', 'created_at', 'modified_at',
            'deleted_at', 'restored_at'
        ]

        extra_kwargs = {
            'email': {
                'required': True,
                'allow_null': False,
                'allow_blank': False,
                'error_messages': {
                    'required': 'Email is required.',
                    'blank': 'Email is required.',
                    'null': 'Email is required.',
                    'invalid': 'Email is wrong. Enter a valid email address.',
                }
            },
            'username': {
                'required': False,
                'allow_blank': True,
            },
            'first_name': {
                'required': False,
                'allow_blank': True,
            },
        }

    # IMAGE

    def validate_image(self, value):
        return validate_profile_image(value) if value else value

    # NESTED AUDIT USER OBJECT

    def _audit_user_summary(self, user):
        if not user:
            return None

        profile = getattr(user, 'profiles', None)

        return {
            'id': user.id,
            'username': user.username,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'profile': {
                'id': profile.id,
                'role': profile.name,
                'is_default': profile.is_default,
            } if profile else None,
        }

    # AUDIT FIELDS

    def get_created_by(self, obj):
        return self._audit_user_summary(obj.created_by)

    def get_modified_by(self, obj):
        return self._audit_user_summary(obj.modified_by)

    def get_deleted_by(self, obj):
        return self._audit_user_summary(obj.deleted_by)

    def get_restored_by(self, obj):
        return self._audit_user_summary(obj.restored_by)

    # FIELD VALIDATIONS

    def validate_first_name(self, value):
        return validate_letters_only(value, 'First name')

    def validate_last_name(self, value):
        return validate_letters_only(value, 'Last name')

    def validate_nationality(self, value):
        return validate_letters_only(value, 'Nationality')

    def validate_emergency_contact_name(self, value):
        return validate_letters_only(value, 'Emergency contact name')

    def validate_emergency_contact_relationship(self, value):
        return validate_letters_only(value, 'Emergency contact relationship')

    def validate_company_name(self, value):
        return validate_general_text(value, 'Company name')

    def validate_permanent_city(self, value):
        return validate_letters_only(value, 'Permanent city')

    def validate_permanent_state(self, value):
        return validate_letters_only(value, 'Permanent state')

    def validate_permanent_country(self, value):
        return validate_letters_only(value, 'Permanent country')

    def validate_current_city(self, value):
        return validate_letters_only(value, 'Current city')

    def validate_current_state(self, value):
        return validate_letters_only(value, 'Current state')

    def validate_current_country(self, value):
        return validate_letters_only(value, 'Current country')

    def validate_permanent_zip_code(self, value):
        return validate_digits_only(
            value, 'Permanent zip code', exact_len=6
        )

    def validate_current_zip_code(self, value):
        return validate_digits_only(
            value, 'Current zip code', exact_len=6
        )

    def validate_phone(self, value):
        return validate_digits_only(
            value, 'Phone number', exact_len=10
        )

    def validate_emergency_contact_number(self, value):
        return validate_digits_only(
            value, 'Emergency contact number', exact_len=10
        )

    def validate_email(self, value):
        value = value.strip().lower()

        qs = User.objects.filter(email__iexact=value)

        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)

        if qs.exists():
            raise serializers.ValidationError(
                'A user with this email already exists.'
            )

        return value

    # INPUT NORMALIZATION

    def to_internal_value(self, data):
        if not hasattr(data, 'keys'):
            raise serializers.ValidationError({
                'non_field_errors': ['Send a JSON object.']
            })

        data = copy_data(data)

        for key in ('communications', 'addresses'):
            raw = data.get(key)

            if isinstance(raw, str):
                try:
                    data[key] = json.loads(raw)
                except ValueError:
                    raise serializers.ValidationError({
                        key: [f'{key} must be valid JSON.']
                    })

        for key, value in list(data.items()):
            if isinstance(value, str):
                data[key] = value.strip()

        for key in ('email', 'username'):
            if isinstance(data.get(key), str):
                data[key] = data[key].lower()

        if isinstance(data.get('gender'), str):
            gender_map = {
                'male': 'Male',
                'female': 'Female',
                'other': 'Other',
            }
            data['gender'] = gender_map.get(
                data['gender'].lower(), data['gender']
            )

        if isinstance(data.get('status'), str):
            status_map = {
                'active': 'Active',
                'inactive': 'Inactive',
            }
            data['status'] = status_map.get(
                data['status'].lower(), data['status']
            )

        if isinstance(data.get('blood_group'), str):
            data['blood_group'] = data['blood_group'].upper()

        for key in ('first_name', 'last_name'):
            if isinstance(data.get(key), str):
                data[key] = data[key].capitalize()

        return super().to_internal_value(data)

    # EXTRA DATA CLEANING

    def _clean_extras(self, attrs, base=()):
        if 'communications' in attrs or base:
            attrs['communications'] = clean_communications(
                list(base) + list(attrs.get('communications', [])),
                self.instance
            )

        if 'addresses' in attrs:
            attrs['addresses'] = clean_addresses(
                attrs['addresses'],
                self.instance
            )

        return attrs

    # VALIDATION

    def validate(self, attrs):
        if self.instance:
            profile = attrs.get(
                'profiles', self.instance.profiles
            )

            company = attrs.get(
                'company_name', self.instance.company_name
            )

            if (
                profile
                and profile.name.lower() == 'client'
                and not (company or '').strip()
            ):
                raise serializers.ValidationError({
                    'company_name':
                        'Company name is required for a Client.'
                })

            # Email and phone changes through communications only.
            for field in ('email', 'phone'):
                if field in attrs:
                    current = getattr(self.instance, field) or ''

                    if str(attrs[field] or '').lower() != current.lower():
                        raise serializers.ValidationError({
                            field:
                                'Use communications to change the primary email or phone.'
                        })

                    attrs.pop(field)

            attrs = self._clean_extras(attrs)

        return attrs

    # UPDATE

    @transaction.atomic
    def update(self, instance, validated_data):
        comms = validated_data.pop('communications', None)
        addrs = validated_data.pop('addresses', None)

        remove_image = validated_data.pop(
            'remove_image', False
        )

        request = self.context.get('request')

        actor = (
            request.user
            if request and request.user.is_authenticated
            else None
        )

        old_image = instance.image if instance.image else None
        new_image = validated_data.get('image')

        if remove_image and new_image:
            raise serializers.ValidationError({
                'image': [
                    'Send either a new image or remove_image, not both.'
                ]
            })

        if remove_image:
            validated_data['image'] = None

        user = super().update(instance, validated_data)

        if old_image and (remove_image or new_image):
            old_image.delete(save=False)

        if comms is not None:
            apply_communications(user, comms, actor)

        if addrs is not None:
            apply_addresses(user, addrs, actor)

        return user

    # OUTPUT

    def to_representation(self, instance):
        ret = super().to_representation(instance)

        profile = instance.profiles

        ret['profiles'] = {
            'id': profile.id,
            'role': profile.name,
            'is_active': instance.is_active,
            'is_default': profile.is_default,
        } if profile else None

        for field in (
            'deleted_at',
            'deleted_by',
            'restored_at',
            'restored_by',
            'modified_by',
        ):
            if ret.get(field) is None:
                ret.pop(field, None)

        if not instance.modified_by:
            ret.pop('modified_at', None)

        # Active email and phone records

        active_contacts = instance.communications.filter(
            is_active=True
        ).order_by('-is_primary', 'id')

        ret['communications'] = [
            {
                'id': contact.id,
                'email': contact.email,
                'phone': contact.phone,
                'is_primary': contact.is_primary,
            }
            for contact in active_contacts
        ]

        # Active addresses

        ret['addresses'] = [
            {
                'id': address.id,
                'address_line_1': address.address_line_1,
                'address_line_2': address.address_line_2,
                'city': address.city,
                'state': address.state,
                'country': address.country,
                'nationality': address.nationality,
                'postal_code': address.postal_code,
                'is_primary': address.is_primary,
            }
            for address in instance.addresses.filter(
                is_active=True
            ).order_by('-is_primary', 'id')
        ]

        return ret






class UserCreateSerializer(UserSerializer):

    profiles = DynamicProfileField(
        slug_field='name',
        queryset=Profile.objects.all(),
        required=True,
        allow_null=False,
        error_messages={
            'required': 'Profile is required.',
            'null': 'Profile is required.',
            'blank': 'Profile is required.',
        }
    )

    password = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
    )

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ['password']

    # --------------------------------
    # PASSWORD VALIDATION
    # --------------------------------

    def validate_password(self, value):
        if not value:
            return value

        from django.contrib.auth.password_validation import (
            validate_password as django_validate_password
        )

        django_validate_password(value)
        validate_password_complexity(value)

        return value

    # --------------------------------
    # INPUT NORMALIZATION
    # --------------------------------

    def to_internal_value(self, data):

        if not hasattr(data, 'keys'):
            return super().to_internal_value(data)

        data = copy_data(data)

        comms = data.get('communications')

        if isinstance(comms, str):
            try:
                comms = json.loads(comms)
                data['communications'] = comms
            except ValueError:
                # Parent serializer will return JSON validation error.
                pass

        if isinstance(comms, list):

            # Find primary email from communications.
            email_items = [
                item for item in comms
                if isinstance(item, dict)
                and item.get('email')
            ]

            if not data.get('email') and email_items:
                primary_email = next(
                    (
                        item for item in email_items
                        if item.get('is_primary') is True
                    ),
                    email_items[0]
                )

                data['email'] = str(
                    primary_email['email']
                ).strip().lower()

            # Find primary phone from communications.
            phone_items = [
                item for item in comms
                if isinstance(item, dict)
                and item.get('phone')
            ]

            if not data.get('phone') and phone_items:
                primary_phone = next(
                    (
                        item for item in phone_items
                        if item.get('is_primary') is True
                    ),
                    phone_items[0]
                )

                data['phone'] = str(
                    primary_phone['phone']
                ).strip()

        return super().to_internal_value(data)

    # --------------------------------
    # CREATE VALIDATION
    # --------------------------------

    def validate(self, attrs):

        email = (attrs.get('email') or '').strip().lower()
        phone = (attrs.get('phone') or '').strip()

        if not email:
            raise serializers.ValidationError({
                'email': 'Email is required.'
            })

        # Default username is email.
        username = (
            attrs.get('username') or email
        ).strip().lower()

        # Username duplicate check.
        if User.objects.filter(
            username__iexact=username
        ).exists():

            field = (
                'username'
                if attrs.get('username')
                else 'email'
            )

            raise serializers.ValidationError({
                field: 'A user with this username already exists.'
            })

        # Client profile validation.
        profile = attrs.get('profiles')

        if (
            profile
            and profile.name.lower() == 'client'
            and not (attrs.get('company_name') or '').strip()
        ):
            raise serializers.ValidationError({
                'company_name':
                    'Company name is required for a Client.'
            })

        # --------------------------------
        # COMMUNICATIONS CLEANING
        # --------------------------------

        comms = attrs.get('communications', [])
        base = []

        # Add top-level email if not already present.
        if email:
            email_exists = any(
                str(item.get('email') or '').strip().lower() == email
                for item in comms
                if isinstance(item, dict)
            )

            if not email_exists:
                base.append({
                    'email': email,
                    'is_primary': True,
                })

        # Add top-level phone if not already present.
        if phone:
            phone_exists = any(
                str(item.get('phone') or '').strip() == phone
                for item in comms
                if isinstance(item, dict)
            )

            if not phone_exists:
                base.append({
                    'phone': phone,
                    'is_primary': True,
                })

        attrs = self._clean_extras(
            attrs,
            base=base
        )

        return attrs

    # --------------------------------
    # USERNAME VALIDATION
    # --------------------------------

    def validate_username(self, value):

        if not value:
            return value

        value = value.strip().lower()

        qs = User.objects.filter(
            username__iexact=value
        )

        if qs.exists():
            raise serializers.ValidationError(
                'A user with this username already exists.'
            )

        return value

    # --------------------------------
    # CREATE USER
    # --------------------------------

    @transaction.atomic
    def create(self, validated_data):

        comms = validated_data.pop(
            'communications', []
        )

        addrs = validated_data.pop(
            'addresses', []
        )

        validated_data.pop('remove_image', None)

        request = self.context.get('request')

        actor = (
            request.user
            if request and request.user.is_authenticated
            else None
        )

        email = (
            validated_data.get('email') or ''
        ).strip().lower()

        # Username fallback.
        if not validated_data.get('username'):
            validated_data['username'] = email

        # Default password.
        password = validated_data.pop(
            'password', None
        )

        if not password:
            prefix = (
                email.split('@')[0]
                if '@' in email
                else email
            )
            password = f'{prefix}@123'

        # Create user.
        user = User.objects.create_user(
            password=password,
            **validated_data
        )

        # Create communication records.
        apply_communications(
            user,
            comms,
            actor
        )

        # Create address records.
        apply_addresses(
            user,
            addrs,
            actor
        )

        return user




# ==========================================
# OTP & AUTH SERIALIZERS
# ==========================================
class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)
    password = serializers.CharField(
        required=True,
        write_only=True,
        trim_whitespace=False
    )

    def validate_email(self, value):
        return value.strip().lower()

class SendOTPSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        email = value.lower().strip()
        check_and_increment_otp_limit(email)
        return email

    # def record_attempt(self):
    #     email = self.validated_data['email'].lower().strip()
    #     record_otp_attempt(email)  # <-- attempt count +1 karega


class VerifyOTPSerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.CharField(max_length=6, min_length=6)


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        email = value.lower().strip()
        check_and_increment_otp_limit(email)
        return email

    # def record_attempt(self):
    #     email = self.validated_data['email'].lower().strip()
    #     record_otp_attempt(email)  # <-- attempt would be count +1


class ResetPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.CharField(max_length=6, min_length=6)
    new_password = serializers.CharField(write_only=True, validators=[validate_password, validate_password_complexity])

class ChangePasswordSerializer(serializers.Serializer):
    """Logged-in user changes their own password: must know the current one."""
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, validators=[validate_password, validate_password_complexity])

    def validate(self, data):
        user = self.context['request'].user
        if not user.check_password(data['old_password']):
            raise serializers.ValidationError({'old_password': 'Your current password is incorrect.'})
        if user.check_password(data['new_password']):
            raise serializers.ValidationError(
                {'new_password': 'This is your previous password. Please choose a new password.'})
        return data

class AdminSetPasswordSerializer(serializers.Serializer):
    """Super Admin / Admin / HR force-sets another user's password — no old password needed."""
    new_password = serializers.CharField(write_only=True, validators=[validate_password, validate_password_complexity])
# ==========================================
# PROFILE SERIALIZER
# ==========================================
class ProfileSerializer(SuggestFieldsMixin, serializers.ModelSerializer):
    class Meta:
        model = Profile
        fields = ['id', 'name', 'is_default', 'created_at']
        read_only_fields = ['id', 'is_default', 'created_at']
        extra_kwargs = {
            'name': {
                'required': True,
                'allow_blank': False,
                'allow_null': False,
                'error_messages': {'required': 'Profile name is required.'}
            }
        }

    def validate_name(self, value):
        value = clean_profile_name(value)
        qs = Profile.objects.filter(name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('Profile with this name already exists.')
        return value

class ClientSerializer(SuggestFieldsMixin, serializers.ModelSerializer):
    created_by = serializers.SerializerMethodField()
    modified_by = serializers.SerializerMethodField()
    deleted_by = serializers.SerializerMethodField()
    restored_by = serializers.SerializerMethodField()
    class Meta:
        model = Client
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'modified_at', 'deleted_at', 'created_by', 'modified_by', 'deleted_by', 'restored_at', 'restored_by', 'is_active']
        # Client-required fields
        extra_kwargs = {
            'first_name': {
                'required': True, 
                'allow_null': False, 
                'allow_blank': False,
                'error_messages': {'required': 'First name is required.'}
            },
            'email_id': {
                'required': True, 
                'allow_null': False, 
                'allow_blank': False,
                'error_messages': {'required': 'Client email ID is required.'}
            },
        }

    def _format_user(self, user):
        return _user_summary(user)

    def get_created_by(self, obj):
        return self._format_user(obj.created_by)

    def get_modified_by(self, obj):
        return self._format_user(obj.modified_by)

    def get_deleted_by(self, obj):
        return self._format_user(obj.deleted_by)

    def get_restored_by(self, obj):                   #restore
        return self._format_user(obj.restored_by)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        # 1. Remove the fields that have null values from the response.
        for field in ['deleted_at', 'deleted_by', 'modified_by', 'restored_at', 'restored_by']:
            if ret.get(field) is None:
                ret.pop(field, None)
        
        # If the record has not been updated yet, do not display modified_at
        if not instance.modified_by:
            ret.pop('modified_at', None)

        return ret


# Project Serializer

class ManagerRelatedField(serializers.PrimaryKeyRelatedField):
    """Accepts only a unique value: user ID (24) or email (manager@example.com)."""
    def to_internal_value(self, data):
        if isinstance(data, int) or (isinstance(data, str) and data.isdecimal()):
            try:
                return self.get_queryset().get(pk=int(data))
            except User.DoesNotExist:
                raise serializers.ValidationError(f"User with ID {data} does not exist.")

        if isinstance(data, str):
            user = self.get_queryset().filter(email__iexact=data.strip()).first()
            if user:
                return user
            raise serializers.ValidationError(f"No user found with email '{data}'.")

        self.fail('incorrect_type', data_type=type(data).__name__)

class ClientRelatedField(serializers.PrimaryKeyRelatedField):          # old client class 
    """Accepts only a unique value: client ID (7) or client email (client@example.com)."""
    def to_internal_value(self, data):
        if isinstance(data, int) or (isinstance(data, str) and data.isdecimal()):
            try:
                return self.get_queryset().get(pk=int(data))
            except Client.DoesNotExist:
                raise serializers.ValidationError(f"Client with ID {data} does not exist.")

        if isinstance(data, str):
            client = self.get_queryset().filter(email_id__iexact=data.strip()).first()
            if client:
                return client
            raise serializers.ValidationError(f"No client found with email '{data}'.")

        self.fail('incorrect_type', data_type=type(data).__name__)


def task_progress(task):
    if task.status and task.status.name == 'Completed':
        return 100
    subs = [s for s in task.subtasks.all() if s.is_active]
    if not subs:
        return 0
    done = sum(1 for s in subs if s.status and s.status.name == 'Completed')
    return round(done * 100 / len(subs))


def project_progress(project):
    tasks = [t for t in project.tasks.all() if t.is_active]
    if not tasks:
        return 0
    return round(sum(task_progress(t) for t in tasks) / len(tasks))


class ProjectSerializer(SuggestFieldsMixin, serializers.ModelSerializer):
    created_by = serializers.SerializerMethodField()
    modified_by = serializers.SerializerMethodField()
    deleted_by = serializers.SerializerMethodField()
    restored_by = serializers.SerializerMethodField()
    attachments = serializers.SerializerMethodField()
    attachments_count = serializers.SerializerMethodField()
    tasks_count = serializers.SerializerMethodField()
    progress_percent = serializers.SerializerMethodField()

    uploaded_files = serializers.ListField(
        child=serializers.FileField(),
        write_only=True,
        required=False,
        allow_empty=True,
    )
    remove_attachment_ids = serializers.ListField(
        child=serializers.IntegerField(),
        write_only=True,
        required=False,
        allow_empty=True,
    )

    # Here, assign a custom field to the `assigned_manager` field.
    assigned_manager = ManagerRelatedField(
        queryset=User.objects.all(), 
        required=False, 
        allow_null=True
    )
    team_leaders = serializers.SerializerMethodField()      # read-only, assigned through its own endpoint
    client = ManagerRelatedField(queryset=User.objects.all(), required=False, allow_null=True)
    
    type = LookupField(category='project_type', required=True, allow_null=False,
                       error_messages={'required': 'Project type is required.'})
    status = LookupField(category='project_status', required=False)

    class Meta:
        model = Project
        fields = '__all__'
        read_only_fields = ['id', 'is_active', 'created_at', 'modified_at', 'deleted_at', 'created_by', 'modified_by', 'deleted_by', 'restored_at', 'restored_by']
        extra_kwargs = {
            'title': {'required': True, 'allow_blank': False, 'allow_null': False,
                        'error_messages': {'required': 'Project title is required.'}},
        }

    def _format_user(self, user):
        return _user_summary(user)

     # Helper method for formatting client data in response
    def _format_client(self, client):
        if not client:
            return None
        return {
            "id": client.id,
            "first_name": client.first_name,
            "last_name": client.last_name,
            "email": client.email,
            "company_name": client.company_name,
            "phone": client.phone,
        }

    def get_created_by(self, obj):
        return self._format_user(obj.created_by)

    def get_restored_by(self, obj):
        return self._format_user(obj.restored_by)

    def get_modified_by(self, obj):
        return self._format_user(obj.modified_by)

    def get_deleted_by(self, obj):
        return self._format_user(obj.deleted_by)

    def get_team_leaders(self, obj):
        request = self.context.get('request')
        if request:
            links = visible_tl_assignments(obj, request.user)
        else:
            links = obj.team_leader_assignments.filter(is_active=True, team_leader__is_active=True)
        return [_user_summary(a.team_leader) for a in links]

    def get_attachments(self, obj):                   # Project_Attachment 
        request = self.context.get('request')
        return ProjectAttachmentSerializer(
            obj.attachments.all(), many=True, context={'request': request}
        ).data

    def get_attachments_count(self, obj):        #Attachmnet_count
        return obj.attachments.count()

    def get_tasks_count(self, obj):              # Task_count        
        return obj.tasks.filter(is_active=True).count()

    def get_progress_percent(self, obj):
        return project_progress(obj)

    def validate(self, attrs):
        new_status = attrs.get('status')
        if self.instance and new_status and new_status.name == 'Completed':
            old_name = self.instance.status.name if self.instance.status else None
            if old_name != 'Completed':
                pending = self.instance.tasks.filter(is_active=True).exclude(status__name='Completed').count()
                if pending:
                    raise serializers.ValidationError({
                        'status': f'Cannot complete this project. {pending} task(s) are not completed yet.'
                    })
        return attrs
        
    def validate_uploaded_files(self, files):
        for f in files:
            validate_single_file(f)
        return files

    def validate_assigned_manager(self, user):
        if user is None:
            return user
        if self.instance and self.instance.assigned_manager_id == user.id:
            raise serializers.ValidationError('This manager is already assigned to the project.')
        if not user.is_active or user.status != 'Active':
            raise serializers.ValidationError('This user is inactive.')
        role = user.profiles.name if user.profiles else None
        if role != 'Manager':
            raise serializers.ValidationError('Only a Manager can be assigned to a project.')
        return user

    def validate_client(self, user):
        if user is None:
            return user
        if not user.is_active or user.status != 'Active':
            raise serializers.ValidationError('This user is inactive.')
        role = user.profiles.name if user.profiles else None
        if role != 'Client':
            raise serializers.ValidationError('Only a Client can be set as the project client.')
        return user

    def validate_title(self, value):
        value = validate_general_text(value, 'Project title', min_len=3, required=True)
        qs = Project.objects.filter(title__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A project with this title already exists.")
        return value

    def validate_description(self, value):
        return validate_description_text(value)

    def validate_date_of_completion(self, value):
        if value and not self.instance and value < timezone.localdate():
            raise serializers.ValidationError("Completion date cannot be in the past for a new project.")
        return value


    def _save_files(self, project, files):
        request = self.context.get('request')
        uploader = request.user if request else None
        for f in files:
            ProjectAttachment.objects.create(project=project, file=f, file_name=f.name, uploaded_by=uploader)

    @transaction.atomic
    def create(self, validated_data):
        files = validated_data.pop('uploaded_files', [])
        validated_data.pop('remove_attachment_ids', None)
        if validated_data.get('status') is None:
            validated_data['status'] = default_lookup('project_status')   # default: Pending
        project = super().create(validated_data)
        self._save_files(project, files)
        return project

    @transaction.atomic
    def update(self, instance, validated_data):
        files = validated_data.pop('uploaded_files', [])
        remove_ids = validated_data.pop('remove_attachment_ids', [])
        project = super().update(instance, validated_data)

        to_remove = {a.id: a for a in project.attachments.filter(id__in=remove_ids)}
        project._removed = [{'id': a.id, 'file_name': a.file_name} for a in to_remove.values()]
        for att in to_remove.values():
            att.file.delete(save=False)
            att.delete()

        self._save_files(project, files)
        project._added = [f.name for f in files]

        missing = [i for i in remove_ids if i not in to_remove]
        if missing:
            current = list(project.attachments.values_list('id', flat=True))
            self._warnings.append(
                f"Attachment id(s) {missing} not found in this project. The file may already "
                f"have been removed, or the id is wrong. Current attachment ids: {current or 'none'}."
            )
        return project

    


    LIST_FIELDS = ('id', 'title', 'type', 'status', 'client', 'assigned_manager', 'team_leaders',
                   'date_of_completion', 'tasks_count', 'attachments_count', 'progress_percent')

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret['client'] = self._format_client(instance.client)
        ret['assigned_manager'] = self._format_user(instance.assigned_manager)
        ret['type'] = {'id': instance.type_id, 'name': instance.type.name} if instance.type else None
        ret['status'] = {'id': instance.status_id, 'name': instance.status.name} if instance.status else None
        if _is_client(self):
            for field in ('created_by', 'modified_by', 'deleted_by', 'restored_by', 'team_leaders'):
                ret.pop(field, None)
        # Do not include null audit fields in the response.
        for field in ['deleted_at', 'deleted_by', 'modified_by', 'restored_at', 'restored_by']:
            if ret.get(field) is None:
                ret.pop(field, None)
        if not instance.modified_by:
            ret.pop('modified_at', None)
        if not self.context.get('include_attachments'):          # list view: short version
            for key in ('client', 'assigned_manager'):
                person = ret.get(key)
                if person:
                    ret[key] = {'id': person['id'],
                                'name': f"{person['first_name']} {person['last_name']}".strip()}
            if 'team_leaders' in ret:
                ret['team_leaders'] = [{'id': p['id'], 'name': f"{p['first_name']} {p['last_name']}".strip()}
                                       for p in ret['team_leaders']]
            ret = {k: ret[k] for k in self.LIST_FIELDS if k in ret}
        if getattr(instance, '_removed', None):
            ret['removed_attachments'] = instance._removed
            ret['note'] = 'Removed attachments are permanently deleted and cannot be restored.'
        if getattr(instance, '_added', None):
            ret['added_files'] = instance._added
        return ret


class TeamLeaderAssignSerializer(serializers.Serializer):
    team_leaders = serializers.ListField(
        child=ManagerRelatedField(queryset=User.objects.all()),
        allow_empty=False,
        error_messages={'required': 'team_leaders is required, for example {{"team_leaders": [9]}}.',
                        'empty': 'Send at least one Team Leader id or email.'})

    def validate_team_leaders(self, users):
        for user in users:
            if not user.is_active or user.status != 'Active':
                raise serializers.ValidationError(f"User {user.id} ({user.email}) is inactive.")
            role = user.profiles.name if user.profiles else None
            if role != 'Team Leader':
                raise serializers.ValidationError(
                    f"User {user.id} ({user.email}) has the profile '{role or 'none'}'. "
                    f"Only a 'Team Leader' can be assigned to a project.")
        return list(dict.fromkeys(users))      # remove duplicates, keep the order

class DeveloperAssignSerializer(serializers.Serializer):
    developers = serializers.ListField(
        child=ManagerRelatedField(queryset=User.objects.all()),
        allow_empty=False,
        error_messages={'required': 'developers is required, for example {{"developers": [9]}}.',
                        'empty': 'Send at least one Developer id or email.'})

    def validate_developers(self, users):
        for user in users:
            if not user.is_active or user.status != 'Active':
                raise serializers.ValidationError(f"User {user.id} ({user.email}) is inactive.")
            role = user.profiles.name if user.profiles else None
            if role != 'Developer':
                raise serializers.ValidationError(
                    f"User {user.id} ({user.email}) has the profile '{role or 'none'}'. "
                    f"Only a 'Developer' can be assigned to a task.")
        return list(dict.fromkeys(users))       # remove duplicates, keep the order

# ==========================================
# PROJECT ATTACHMENT SERIALIZER
# ==========================================
ALLOWED_IMAGE_EXTENSIONS = ['.png', '.jpg', '.jpeg', '.webp']
MAX_IMAGE_SIZE = 2 * 1024 * 1024  # 2MB


def validate_profile_image(f):
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise serializers.ValidationError('Profile photo must be a PNG, JPG or WEBP image.')
    if f.size > MAX_IMAGE_SIZE:
        raise serializers.ValidationError('Profile photo cannot be larger than 2MB.')
    return f

ALLOWED_EXTENSIONS = ['.pdf', '.png', '.jpg', '.jpeg', '.doc', '.docx', '.xlsx', '.txt']
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB

def validate_single_file(f):
    if f.size > MAX_FILE_SIZE:
        raise serializers.ValidationError(f"'{f.name}' exceeds 10MB.")
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise serializers.ValidationError(f"File type '{ext}' is not allowed.")
    return f

class ProjectAttachmentSerializer(serializers.ModelSerializer):
    uploaded_by = serializers.SerializerMethodField()
     

    class Meta:
        model = ProjectAttachment
        fields = ['id', 'file', 'file_name', 'uploaded_by', 'uploaded_at']
        read_only_fields = fields

    def get_uploaded_by(self, obj):
        return _user_summary(obj.uploaded_by)
        
class TaskAttachmentSerializer(serializers.ModelSerializer):
    uploaded_by = serializers.SerializerMethodField()

    class Meta:
        model = TaskAttachment
        fields = ['id', 'file', 'file_name', 'uploaded_by', 'uploaded_at']
        read_only_fields = fields

    def get_uploaded_by(self, obj):
        user = obj.uploaded_by
        if not user:
            return None
        return {'id': user.id, 'name': f'{user.first_name} {user.last_name}'.strip() or user.email}

    
# ==========================================
# PROJECT TASK + COMMENT SERIALIZERS
# ==========================================

def _is_client(serializer):
    request = serializer.context.get('request')
    return bool(request and role_of(request.user) == 'Client')

def _user_summary(user):
    if not user:
        return None
    return {
        "id": user.id,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "role": user.profiles.name if user.profiles else None,
    }


class TaskCommentSerializer(SuggestFieldsMixin, serializers.ModelSerializer):
    class Meta:
        model = TaskComment
        fields = ['id', 'task', 'user', 'comment', 'hours_spent', 'created_at', 'modified_at']
        read_only_fields = ['id', 'task', 'user', 'created_at', 'modified_at']
        extra_kwargs = {'comment': {'required': True, 'allow_blank': False, 'allow_null': False,
                            'error_messages': {'required': 'Comment is required.'}}}

    def validate_hours_spent(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError("Hours spent must be greater than 0.")
        return value

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret['user'] = _user_summary(instance.user)
        if not instance.modified_at or (instance.modified_at - instance.created_at).total_seconds() < 1:
            ret.pop('modified_at', None)
        return ret


class ProjectTaskSerializer(SuggestFieldsMixin, serializers.ModelSerializer):
    created_by = serializers.SerializerMethodField()
    modified_by = serializers.SerializerMethodField()
    comments = serializers.SerializerMethodField()
    comments_count = serializers.SerializerMethodField()
    attachments_count = serializers.SerializerMethodField()

    # id ya email se user assign hoga (ManagerRelatedField ki tarah)
    assigned_to = ManagerRelatedField(queryset=User.objects.all(), many=True, required=False, write_only=True)
    status = LookupField(category='task_status', required=False)
    team_leader = ManagerRelatedField(queryset=User.objects.all(), required=False, allow_null=True)

    def validate_team_leader(self, user):
        request = self.context.get('request')
        if not request or role_of(request.user) not in ('Super Admin', 'Admin', 'Manager'):
            raise serializers.ValidationError('Only a Super Admin, Admin or Manager can set the Team Leader.')
        project = self.context.get('project') or self.instance.project
        if user and not project.team_leader_assignments.filter(team_leader=user, is_active=True).exists():
            raise serializers.ValidationError('This Team Leader is not assigned to the project.')
        return user

    class Meta:
        model = ProjectTask
        fields = '__all__'
        read_only_fields = ['id', 'project', 'is_active', 'completion_date', 'created_at', 'modified_at',
                    'created_by', 'modified_by','deleted_at', 'deleted_by', 'owner_manager']
        extra_kwargs = {
            'title': {'required': True, 'allow_blank': False, 'allow_null': False,
                              'error_messages': {'required': 'Task title is required.'}},
            'start_date': {'required': True, 'allow_null': False,
                              'error_messages': {'required': 'Start date is required.'}},
            'deadline_date': {'required': True, 'allow_null': False,
                              'error_messages': {'required': 'Deadline date is required.'}},
        }

    def get_created_by(self, obj):
        return _user_summary(obj.created_by)

    def get_modified_by(self, obj):
        return _user_summary(obj.modified_by)

    def get_comments(self, obj):
        return TaskCommentSerializer(obj.comments.filter(is_active=True), many=True).data

    def get_comments_count(self, obj):
        return obj.comments.filter(is_active=True).count()

    def get_attachments_count(self, obj):
        return obj.attachments.count()

    progress_percent = serializers.SerializerMethodField()

    def get_progress_percent(self, obj):
        return task_progress(obj)

    def validate_assigned_to(self, users):
        for user in users:
            if not user.is_active or user.status != 'Active':
                raise serializers.ValidationError('One of the selected users is inactive.')
            role = user.profiles.name if user.profiles else None
            if role != 'Developer':
                raise serializers.ValidationError('Only a Developer can be assigned to a task.')
            project = self.context.get('project') or (self.instance.project if self.instance else None)
            if project and not project.developer_assignments.filter(developer=user, is_active=True).exists():
                raise serializers.ValidationError('Add this Developer to the project first.')
        return users

    def validate_title(self, value):
        value = validate_general_text(value, 'Task title', min_len=3, required=True)
        project = self.context.get('project') or (self.instance.project if self.instance else None)
        qs = ProjectTask.objects.filter(project=project, title__iexact=value, is_active=True)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A task with this title already exists in this project.")
        return value

    def validate_start_date(self, value):
        if value and not self.instance and value < timezone.localdate():
            raise serializers.ValidationError("Start date cannot be in the past for a new task.")
        return value

    def validate_deadline_date(self, value):
        if value and not self.instance and value < timezone.localdate():
            raise serializers.ValidationError("Deadline date cannot be in the past for a new task.")
        return value

    def validate_description(self, value):
        return validate_description_text(value)

    def validate_estimated_hours(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError("Estimated hours must be greater than 0.")
        return value

    def validate(self, attrs):
        project = self.context.get('project') or (self.instance.project if self.instance else None)
        start = attrs.get('start_date', self.instance.start_date if self.instance else None)
        deadline = attrs.get('deadline_date', self.instance.deadline_date if self.instance else None)
        if start and deadline and deadline < start:
            raise serializers.ValidationError({'deadline_date': "Deadline date cannot be before the start date."})
        if project and project.date_of_completion and deadline and deadline > project.date_of_completion:
            raise serializers.ValidationError({
                'deadline_date': f"Deadline date cannot be after the project's completion date ({project.date_of_completion})."
            })

         
        new_status = attrs.get('status')
        if self.instance and new_status and new_status.name == 'Completed':
            old_name = self.instance.status.name if self.instance.status else None
            if old_name != 'Completed':
                pending = self.instance.subtasks.filter(is_active=True).exclude(status__name='Completed').count()
                if pending:
                    raise serializers.ValidationError({
                        'status': f'Cannot complete this task. {pending} subtask(s) are not completed yet.'
                    })
        return attrs

    def create(self, validated_data):
        assignees = validated_data.pop('assigned_to', [])     # <-- naya: pehle nikal lo
        validated_data['status'] = default_lookup('task_status')
        task = super().create(validated_data)

        request = self.context.get('request')
        by_user = request.user if request else None
        for dev in assignees:
            TaskDeveloperAssignment.objects.create(task=task, developer=dev, created_by=by_user)
        return task

    def update(self, instance, validated_data):
        validated_data.pop('assigned_to', None)   # <-- Developer assignment ab alag dedicated endpoint se hogi, yaha ignore karo
        old_name = instance.status.name if instance.status else None
        new_obj = validated_data.get('status', instance.status)
        new_name = new_obj.name if new_obj else None
        if new_name == 'Completed' and old_name != 'Completed':
            validated_data['completion_date'] = timezone.localdate()
        elif new_name != 'Completed' and old_name == 'Completed':
            validated_data['completion_date'] = None
        return super().update(instance, validated_data)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        project = instance.project
        ret['project'] = {"id": project.id, "title": project.title}
        # Client ko staff ki details nahi dikhani
        if not _is_client(self):
            ret['project']['created_by'] = _user_summary(project.created_by)    # Super Admin / Admin, role ke saath
            ret['project']['manager'] = _user_summary(project.assigned_manager)  # abhi kaun sambhal raha hai
        ret['status'] = {'id': instance.status_id, 'name': instance.status.name} if instance.status else None
        ret['assigned_to'] = [_user_summary(a.developer) for a in
                              instance.developer_assignments.filter(is_active=True).select_related('developer')]
        ret['team_leader'] = _user_summary(instance.team_leader)
        ret.pop('owner_manager', None)

        if _is_client(self):
            for field in ('comments', 'comments_count','attachments_count', 'estimated_hours', 'created_by', 'modified_by', 'team_leader'):
                ret.pop(field, None)
            if ret.get('assigned_to'):
                ret['assigned_to'] = [{k: u[k] for k in ('id', 'first_name', 'last_name')} for u in ret['assigned_to']]
        for field in ['deleted_at', 'deleted_by', 'modified_by']:
            if ret.get(field) is None:
                ret.pop(field, None)
        if not instance.modified_by:
            ret.pop('modified_at', None)
        if not self.context.get('include_comments'):
            ret.pop('comments', None)
        return ret

class SubTaskSerializer(SuggestFieldsMixin, serializers.ModelSerializer):
    created_by = serializers.SerializerMethodField()
    modified_by = serializers.SerializerMethodField()
    assigned_developer = ManagerRelatedField(queryset=User.objects.all(), required=False, allow_null=True)
    status = LookupField(category='task_status', required=False)

    class Meta:
        model = SubTask
        fields = '__all__'
        read_only_fields = ['id', 'task', 'is_active', 'completion_date', 'created_at', 'modified_at',
                            'created_by', 'modified_by', 'deleted_at', 'deleted_by']
        extra_kwargs = {
            'title': {'required': True, 'allow_blank': False, 'allow_null': False,
                      'error_messages': {'required': 'SubTask title is required.'}},
        }

    def get_created_by(self, obj):
        return _user_summary(obj.created_by)

    def get_modified_by(self, obj):
        return _user_summary(obj.modified_by)

    def validate_assigned_developer(self, user):
        if user is None:
            return user
        if not user.is_active or user.status != 'Active':
            raise serializers.ValidationError(
                f"User {user.id} ({user.email}) is inactive (deleted). Choose another active Developer.")
        role = user.profiles.name if user.profiles else None
        if role != 'Developer':
            raise serializers.ValidationError(
                f"User {user.id} ({user.email}) has the profile '{role or 'none'}'. "
                f"Only a 'Developer' can be assigned to a SubTask.")
        task = self.context.get('task') or (self.instance.task if self.instance else None)
        if task and not task.project.developer_assignments.filter(developer=user, is_active=True).exists():
            raise serializers.ValidationError('Add this Developer to the project first.')
        return user

    def validate_title(self, value):
        value = validate_general_text(value, 'SubTask title', min_len=3, required=True)
        task = self.context.get('task') or (self.instance.task if self.instance else None)
        qs = SubTask.objects.filter(task=task, title__iexact=value, is_active=True)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A SubTask with this title already exists in this task.")
        return value

    def validate_deadline_date(self, value):
        if value and not self.instance and value < timezone.localdate():
            raise serializers.ValidationError("Deadline date cannot be in the past for a new SubTask.")
        return value

    def validate_description(self, value):
        return validate_description_text(value)

    def validate(self, attrs):
        task = self.context.get('task') or (self.instance.task if self.instance else None)
        deadline = attrs.get('deadline_date', self.instance.deadline_date if self.instance else None)
        if task and task.deadline_date and deadline and deadline > task.deadline_date:
            raise serializers.ValidationError({
                'deadline_date': f"Deadline cannot be after the parent task's deadline ({task.deadline_date})."})
        return attrs

    def create(self, validated_data):
        validated_data['status'] = default_lookup('task_status')
        return super().create(validated_data)

    def update(self, instance, validated_data):
        old_name = instance.status.name if instance.status else None
        new_name = (validated_data.get('status', instance.status) or instance.status)
        new_name = new_name.name if new_name else None
        if new_name == 'Completed' and old_name != 'Completed':
            validated_data['completion_date'] = timezone.localdate()
        elif new_name != 'Completed' and old_name == 'Completed':
            validated_data['completion_date'] = None
        return super().update(instance, validated_data)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        task = instance.task
        project = task.project
        ret['task'] = {
            'id': task.id,
            'title': task.title,
            'team_leader': _user_summary(task.team_leader),               
            'project': {
                'id': project.id,
                'title': project.title,
                'manager': _user_summary(project.assigned_manager),       
            },
        }
        ret['status'] = {'id': instance.status_id, 'name': instance.status.name} if instance.status else None
        ret['assigned_developer'] = _user_summary(instance.assigned_developer)
        for field in ['deleted_at', 'deleted_by', 'modified_by']:
            if ret.get(field) is None:
                ret.pop(field, None)
        if not instance.modified_by:
            ret.pop('modified_at', None)
        return ret


class PrioritySerializer(serializers.ModelSerializer):

    class Meta:
        model = Priority
        fields = [
            'id',
            'name',
            'is_default'
        ]

class IssueSerializer(serializers.ModelSerializer):

    project = serializers.CharField(
        source='project.title',
        read_only=True
    )

    priority = serializers.CharField(
        source='priority.name',
        read_only=True
    )

    class Meta:
        model = Issue

        fields = [
            'id',
            'title',
            'description',
            'status',
            'priority',
            'project',
            'task',
            'subtask',
            'reserved_at',
            'created_by',
            'created_at',
            'updated_at'
        ]

        read_only_fields = [
            'id',
            'reserved_at',
            'created_by',
            'created_at',
            'updated_at'
        ]