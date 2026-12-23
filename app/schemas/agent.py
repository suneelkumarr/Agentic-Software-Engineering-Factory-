from dataclasses import dataclass

@dataclass(frozen=True)
class AgentManifest:
    name: str
    description: str
    version: str
    capabilities: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    enabled: bool = True

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Agent name cannot be empty")

        if not isinstance(self.description, str) or not self.description.strip():
            raise ValueError("Agent description cannot be empty")

        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("Agent version cannot be empty")

        if not isinstance(self.enabled, bool):
            raise TypeError("enabled must be a boolean")

        normalized_capabilities = self._normalize_values(
            self.capabilities, "capabilities"
        )
        normalized_tags = self._normalize_values(self.tags, "tags")

        object.__setattr__(self, "name", self.name.strip().lower())
        object.__setattr__(
            self, "description", self.description.strip()
        )
        object.__setattr__(
            self, "version", self.version.strip()
        )
        object.__setattr__(
            self, "capabilities", normalized_capabilities
        )
        object.__setattr__(self, "tags", normalized_tags)

    @staticmethod
    def _normalize_values(
        values: tuple[str, ...],
        field_name: str,
    ) -> tuple[str, ...]:

        if not isinstance(values, (tuple, list)):
            raise TypeError(f"{field_name} must be a tuple or list")

        normalized = []

        for value in values:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(
                    f"{field_name} must contain non-empty strings"
                )

            normalized.append(value.strip().lower())

        if len(normalized) != len(set(normalized)):
            raise ValueError(
                f"{field_name} cannot contain duplicates"
            )

        return tuple(normalized)