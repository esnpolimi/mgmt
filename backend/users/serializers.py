from datetime import date, datetime

from django.contrib.auth.models import Group
from rest_framework import serializers
from profiles.serializers import ProfileListViewSerializer
from .models import User
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

import logging

logger = logging.getLogger(__name__)


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        logger.info(f"Authenticating user: {user}")
        token = super().get_token(user)
        token['user_id'] = user.profile.email
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data['refresh'] = str(self.get_token(self.user))
        return data


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        exclude = ['password']
        # privilege fields are changed only through dedicated Board-gated endpoints
        read_only_fields = [
            'is_superuser', 'is_staff', 'groups', 'user_permissions',
            'can_manage_content', 'can_manage_casse', 'can_view_casse_import',
        ]


class LoginSerializer(serializers.Serializer):
    email = serializers.CharField()
    password = serializers.CharField(write_only=True)


class UserWithProfileAndGroupsSerializer(serializers.ModelSerializer):
    profile = ProfileListViewSerializer(read_only=True)
    group = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['profile', 'group']

    @staticmethod
    def get_group(obj):
        first_group = obj.groups.first()
        return first_group.name if first_group else None


# Serializer for React, fetched at login time
class UserReactSerializer(serializers.ModelSerializer):
    groups = serializers.StringRelatedField(many=True)
    permissions = serializers.SerializerMethodField()
    profile = ProfileListViewSerializer(read_only=True)
    effective_can_manage_casse = serializers.SerializerMethodField()
    effective_can_view_casse_import = serializers.SerializerMethodField()
    effective_can_manage_content = serializers.SerializerMethodField()
    restricted_accounts = serializers.SerializerMethodField()

    class Meta:
        model = User
        exclude = ['password', 'user_permissions']

    @classmethod
    def get_permissions(cls, obj):
        """ Get all permissions assigned to the user. """
        user_permissions = obj.user_permissions.values_list('codename', flat=True)
        group_permissions = obj.groups.values_list('permissions__codename', flat=True)
        permissions = set(user_permissions).union(
            permission for permission in group_permissions if permission is not None
        )
        # Virtual permission: manage_content — implicit for Board, explicit for flagged users.
        if obj.groups.filter(name='Board').exists() or getattr(obj, 'can_manage_content', False):
            permissions.add('manage_content')
        return list(permissions)

    @staticmethod
    def _is_in(obj, group_name: str):
        return obj.groups.filter(name=group_name).exists()

    def get_effective_can_manage_casse(self, obj):
        return (
            obj.can_manage_casse
            or self._is_in(obj, 'Attivi')
            or self._is_in(obj, 'Board')
        )

    def get_effective_can_view_casse_import(self, obj):
        return (
            obj.can_view_casse_import
            or self._is_in(obj, 'Attivi')
            or self._is_in(obj, 'Board')
        )

    def get_effective_can_manage_content(self, obj):
        return obj.can_manage_content or self._is_in(obj, 'Board')

    def get_restricted_accounts(self, obj):
        if self._is_in(obj, 'Board'):
            return []
        if self.get_effective_can_view_casse_import(obj) and (
                self._is_in(obj, 'Attivi') or self._is_in(obj, 'Aspiranti')):
            return ['SumUp']
        return []

    def to_representation(self, instance):
        """ Convert date fields to ISO 8601 strings. """
        representation = super().to_representation(instance)
        for key, value in representation.items():
            if isinstance(value, (date, datetime)):
                representation[key] = value.isoformat()
        return representation


class GroupListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Group
        fields = ['id', 'name']


class UserGroupEditSerializer(serializers.ModelSerializer):
    group = serializers.CharField(required=False, write_only=True)

    class Meta:
        model = User
        fields = ['group']

    def update(self, instance, validated_data):
        group_name = validated_data.pop('group', None)
        if group_name is not None:
            try:
                group = Group.objects.get(name=group_name)
                instance.groups.set([group])
            except Group.DoesNotExist:
                raise serializers.ValidationError({'group': 'Il gruppo specificato non esiste.'})
        return super().update(instance, validated_data)


class FinancePermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['can_manage_casse', 'can_view_casse_import', 'can_manage_content']
