"""Validator for Artifactory OSS configuration."""

import re
from typing import Any, ClassVar, override

from .base import BaseValidator, ValidationResult

JOIN_KEY_PARTS = 3  # prefix.algorithm.value
HEX_JOIN_KEY = re.compile(r"[0-9a-fA-F]{32}|[0-9a-fA-F]{64}")


def _type_message(
    key_path: str, expected: type | tuple[type, ...], value: object
) -> str:
    """Describe a value whose type is not the expected one."""
    names = expected if isinstance(expected, tuple) else (expected,)
    return (
        f"Key '{key_path}' must be of type "
        f"{' or '.join(t.__name__ for t in names)}, got {type(value).__name__}"
    )


class ArtifactoryOSSValidator(BaseValidator):
    """Validates system.yaml for OSS compatibility."""

    # Keys that are not supported in OSS version
    INVALID_OSS_KEYS: ClassVar[set[str]] = {
        "artifactory.primary",
        "artifactory.pool",
        "artifactory.javaOpts",
        "artifactory.network",
        "artifactory.cache",
        "artifactory.security",
        "artifactory.access",
        "shared.database.properties",
    }

    # Required keys with their expected types
    REQUIRED_KEYS: ClassVar[dict[str, type | tuple[type, ...]]] = {
        "configVersion": (int, float),
        "shared.security.joinKey": str,
        "shared.node.id": str,
        "shared.database.type": str,
    }

    # Optional but recommended keys
    RECOMMENDED_KEYS: ClassVar[dict[str, type | tuple[type, ...]]] = {
        "shared.node.ip": str,
        "shared.node.haEnabled": bool,
        "shared.database.driver": str,
        "shared.database.url": str,
        "shared.database.username": str,
        "shared.database.password": str,
    }

    @override
    def validate(self, config: dict[str, Any]) -> ValidationResult:
        """Validate configuration for OSS edition.

        Args:
            config: Configuration dictionary to validate

        Returns:
            ValidationResult with errors and warnings
        """
        result = ValidationResult(errors=[], warnings=[])

        # Check for invalid keys
        self._check_invalid_keys(config, result)

        # Check required keys
        self._check_required_keys(config, result)

        # Check recommended keys
        self._check_recommended_keys(config, result)

        # Validate specific values
        self._validate_values(config, result)

        return result

    def _check_invalid_keys(
        self, config: dict[str, Any], result: ValidationResult
    ) -> None:
        """Check for keys that are invalid in OSS version."""
        all_keys = set(self._find_keys_recursive(config))

        for invalid_key in self.INVALID_OSS_KEYS:
            # Check both exact match and prefix match
            matching_keys = [
                key
                for key in all_keys
                if key == invalid_key or key.startswith(f"{invalid_key}.")
            ]

            for key in matching_keys:
                result.add_error(
                    f"Key '{key}' is not supported in OSS version. "
                    "This key is only available in Pro/Enterprise editions."
                )

    def _check_required_keys(
        self, config: dict[str, Any], result: ValidationResult
    ) -> None:
        """Check that all required keys are present, set and of the right type."""
        for key_path, expected in self.REQUIRED_KEYS.items():
            if not self._key_exists(config, key_path):
                result.add_error(f"Required key '{key_path}' is missing")
                continue
            value = self._get_value(config, key_path)
            if value is None or value == "":
                result.add_error(f"Required key '{key_path}' must not be empty")
            elif isinstance(value, bool) or not isinstance(value, expected):
                result.add_error(_type_message(key_path, expected, value))

    def _check_recommended_keys(
        self, config: dict[str, Any], result: ValidationResult
    ) -> None:
        """Warn about recommended keys that are missing or of the wrong type."""
        for key_path, expected in self.RECOMMENDED_KEYS.items():
            if not self._key_exists(config, key_path):
                result.add_warning(
                    f"Recommended key '{key_path}' is missing. "
                    "This may affect functionality."
                )
                continue
            value = self._get_value(config, key_path)
            if value is not None and not isinstance(value, expected):
                result.add_warning(_type_message(key_path, expected, value))

    def _validate_values(
        self, config: dict[str, Any], result: ValidationResult
    ) -> None:
        """Validate specific configuration values."""
        # Validate configVersion
        config_version = self._get_value(config, "configVersion")
        if config_version is not None and config_version != 1:
            result.add_warning(
                f"configVersion {config_version} may not be fully supported. "
                "Version 1 is recommended for OSS."
            )

        # Validate database type
        db_type = self._get_value(config, "shared.database.type")
        if isinstance(db_type, str) and db_type not in ["postgresql", "derby"]:
            result.add_error(
                f"Database type '{db_type}' is not supported. "
                "Use 'postgresql' or 'derby'."
            )

        # Validate joinKey format
        join_key = self._get_value(config, "shared.security.joinKey")
        if isinstance(join_key, str) and not self._is_valid_join_key(join_key):
            result.add_error(
                "Invalid joinKey format. It should be a 32 or 64 character hex "
                "string, or an encrypted string in the format: "
                "'prefix.algorithm.encryptedValue'"
            )

        # Check for PostgreSQL-specific requirements
        if db_type == "postgresql":
            pg_keys = [
                "shared.database.driver",
                "shared.database.url",
                "shared.database.username",
                "shared.database.password",
            ]
            for key in pg_keys:
                if self._get_value(config, key) in (None, ""):
                    result.add_error(f"PostgreSQL requires '{key}' to be configured")

    def _is_valid_join_key(self, join_key: object) -> bool:
        """Check for a plain hex key (as sapo generates) or an encrypted one."""
        if not isinstance(join_key, str):
            return False
        if HEX_JOIN_KEY.fullmatch(join_key):
            return True
        # Encrypted: prefix.algorithm.encryptedValue
        parts = join_key.split(".")
        return len(parts) >= JOIN_KEY_PARTS and all(parts)
