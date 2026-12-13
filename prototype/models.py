"""Core models for CGDB project.

This module contains the core models for the CGDB project:
- BaseModel: Abstract base model with common fields
- ResearchGroup: Represents a research group within the institution
- Organisation: An institution people belong to
- Researcher: A person who appears in the data, with or without a login
- Project: Represents a research project within the institution

These models form the foundation for the entire CGDB system.

Author: Dennis Handy
Date: July 18, 2025 (consolidated from organisation app)
"""

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.db import models
from guardian.models import UserObjectPermissionBase

from prototype.middleware import get_current_user


class BaseModel(models.Model):
    """Abstract base model with common fields for all models."""

    created_at = models.DateTimeField(
        auto_now_add=True,
        blank=True,
        null=True,
        editable=False,
    )
    modified_at = models.DateTimeField(
        auto_now=True,
        blank=True,
        null=True,
        editable=False,
    )
    created_by = models.ForeignKey(
        User,
        related_name="%(class)s_created",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
    )
    updated_by = models.ForeignKey(
        User,
        related_name="%(class)s_updated",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
    )

    class Meta:
        """Mark as abstract and order newest-modified first."""

        abstract = True
        ordering = ["-modified_at", "-created_at"]

    def save(self, *args: object, **kwargs: object) -> None:
        """Set created_by/updated_by from the current request user, if any.

        Covers every write path uniformly (admin, DRF, management commands
        run inside a request) via CurrentUserMiddleware's thread-local
        state. Outside a request (shell, migrations, background jobs)
        get_current_user() returns None and the fields are left untouched —
        the correct fallback, not an error.
        """
        user = get_current_user()
        if user is not None and getattr(user, "is_authenticated", False):
            if not self.pk:
                self.created_by = user
            self.updated_by = user
        super().save(*args, **kwargs)


class ResearchGroup(BaseModel):
    """A research group of the own institution.

    Groups of other institutions are not recorded; a person's external
    affiliation is ``Researcher.organisation``.

    Attributes:
        label (CharField): The name or label of the research group.
        head_of_group (ForeignKey): Head of the group, if known.
    """

    label = models.CharField(max_length=100)
    head_of_group = models.ForeignKey(
        "Researcher",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="group_head",
    )
    # Not currently read by any application code -- Project.members has a
    # real, wired-up sync to Guardian permissions (see
    # ProjectAdmin._sync_member_permissions), this field does not have an
    # equivalent sync yet. Left as-is rather than removed or half-wired.
    auth_group = models.OneToOneField(
        Group,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
    )

    def __str__(self) -> str:
        """Returns a human-readable representation of the research group."""
        return f"{self.label}"


# Family name that migration 0007 gives researchers it found without a name.
UNNAMED_RESEARCHER = "(unnamed)"


class Organisation(BaseModel):
    """An institution people belong to: a university, a lab or a company.

    Researchers without an organisation belong to the own institution.
    Lives in prototype, next to Researcher, so that later apps can reuse it
    without prototype depending on them.
    """

    KIND_CHOICES = [
        ("university", "University"),
        ("lab", "Laboratory"),
        ("company", "Company"),
        ("other", "Other"),
    ]
    name = models.CharField(max_length=200, unique=True)
    kind = models.CharField(
        max_length=20, choices=KIND_CHOICES, default="other"
    )
    country = models.CharField(max_length=100, blank=True)

    class Meta:
        """Sort alphabetically, as dropdowns list them."""

        ordering = ["name"]

    def __str__(self) -> str:
        """Return the organisation's name."""
        return self.name


class Researcher(BaseModel):
    """A person who appears in the data, whether or not they log in.

    The name belongs to the person, not to a login: ``user`` is set only for
    people who log in, and the name is not synced from it afterwards.

    Attributes:
        given_name (CharField): Given name; may be empty for single names.
        family_name (CharField): Family name, used for sorting.
        email (EmailField): Contact address, optional.
        organisation (ForeignKey): Institution of the person; empty means
            the own institution.
        user (OneToOneField): Login of the person, if they have one.
        academic_rank (CharField): The academic rank of the researcher.
        position (CharField): The position or role of the researcher.
        orcid (CharField): ORCID iD; unique when filled.
    """

    given_name = models.CharField(max_length=100, blank=True)
    family_name = models.CharField(max_length=100)
    email = models.EmailField(blank=True)
    organisation = models.ForeignKey(
        Organisation,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="researchers",
        help_text="Leave empty for members of the own institution.",
    )
    user = models.OneToOneField(
        User,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        help_text="Only for people who log in. Leave empty for everyone else.",
    )
    ACADEMIC_RANK_CHOICES = [
        ("P", "Professor"),
        ("D", "Doctor"),
        ("M", "MSc"),
        ("B", "BSc"),
        ("S", "Student"),
        ("U", "unknown"),
    ]
    academic_rank = models.CharField(
        max_length=5,
        choices=ACADEMIC_RANK_CHOICES,
        default="U",
    )
    POSITION_CHOICES = [
        ("P", "Professor"),
        ("PhDS", "PhD student"),
        ("SHK", "Student Assistant"),
        ("WHB", "Research Assistant (Bachelor's degree)"),
        ("WHK", "Research Assistant"),
        ("WiMa", "Research Associate"),
        ("LH", "Head of Laboratory"),
        ("TM", "Technician"),
        ("EX", "External"),
    ]
    position = models.CharField(max_length=5, choices=POSITION_CHOICES)
    orcid = models.CharField(
        verbose_name="ORCID iD", max_length=50, blank=True
    )

    class Meta:
        """Sort by name and keep a filled ORCID unique."""

        verbose_name = "researcher"
        verbose_name_plural = "researchers"
        ordering = ["family_name", "given_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["orcid"],
                condition=~models.Q(orcid=""),
                name="researcher_orcid_unique_when_filled",
            ),
        ]

    def __str__(self) -> str:
        """Return "Family name, Given name", or the family name alone."""
        if self.given_name:
            return f"{self.family_name}, {self.given_name}"
        return self.family_name


class Project(BaseModel):
    """Represents a research project within the institution.

    Attributes:
        title (CharField): The full name of the research project.
        subtitle (CharField): Subtitle of the project (optional).
        label (CharField): A short label or identifier for the project.
        principal_investigator (ManyToManyField): Researchers leading the
            project. Metadata only: access comes from ``members`` and the
            role "Principal Investigator", never from this field.
        research_group (ManyToManyField): Research groups of the own
            institution the project belongs to (optional).
        parent (ForeignKey): Parent project (optional).
        start_date (DateField): The project's starting date (optional).
        deadline (DateField): The project's deadline (optional).
        description (TextField): A description of the research project (optional).
        status (CharField): Project status - FIXED: Was BooleanField(default=None)
        public (BooleanField): Indicates whether the project is public.
        kind (CharField): Research, service (for an external client, #364)
            or shared (locations used by several projects).

    Methods:
        __str__(): Returns a human-readable representation of the research project.
    """

    title = models.CharField(max_length=200)
    subtitle = models.CharField(max_length=200, blank=True)
    label = models.CharField(max_length=50)
    principal_investigator = models.ManyToManyField(
        Researcher,
        verbose_name="project lead",
        help_text=(
            "Who leads the project. Used in metadata and exports; it grants "
            "no access. Access comes from membership and role."
        ),
    )
    associated_investigator = models.ManyToManyField(
        Researcher,
        related_name="associated_investigator",
        blank=True,
    )
    research_group = models.ManyToManyField(
        ResearchGroup,
        blank=True,
        help_text=(
            "Research groups of the own institution. Leave empty for service "
            "projects and projects led from outside; external affiliation is "
            "recorded on each researcher's organisation."
        ),
    )
    parent = models.ForeignKey(
        "Project",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
    )
    start_date = models.DateField(
        blank=True,
        null=True,
    )
    deadline = models.DateField(
        blank=True,
        null=True,
    )
    description = models.TextField(blank=True)

    STATUS_CHOICES = [
        ("ACTIVE", "Active"),
        ("COMPLETED", "Completed"),
        ("PAUSED", "Paused"),
        ("CANCELLED", "Cancelled"),
    ]

    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default="ACTIVE",
        help_text="Current status of the project",
    )

    public = models.BooleanField(
        default=False,
        help_text="Is the project currently public?",
    )

    RESEARCH = "research"
    SERVICE = "service"
    SHARED = "shared"
    KIND_CHOICES = [
        (RESEARCH, "Research"),
        (SERVICE, "Service"),
        (SHARED, "Shared resources"),
    ]
    kind = models.CharField(
        max_length=10,
        choices=KIND_CHOICES,
        default=RESEARCH,
        help_text=(
            "Service: measurements for an external client, one project per"
            " incoming service order. Shared: locations used by several"
            " projects, such as weather stations."
        ),
    )

    members = models.ManyToManyField(
        User,
        blank=True,
        related_name="member_projects",
        help_text=(
            "Team members with working access to this project. "
            "Members automatically receive view, add, and change permissions. "
            "Delete access must be granted explicitly via the Permissions tab."
        ),
    )

    def __str__(self) -> str:
        """Returns a human-readable representation of the research project."""
        return str(self.label)

    def clean(self) -> None:
        """Check the dates, and that a service project is not public."""
        super().clean()
        errors: dict[str, str] = {}
        if (
            self.start_date
            and self.deadline
            and self.start_date > self.deadline
        ):
            errors["deadline"] = "Deadline must be on or after the start date."
        if self.kind == self.SERVICE and self.public:
            errors["public"] = (
                "A service project holds a client's data and is never public."
            )
        if errors:
            raise ValidationError(errors)


class ProjectUserObjectPermission(UserObjectPermissionBase):
    """User object permissions for Project model."""

    content_object = models.ForeignKey(Project, on_delete=models.CASCADE)
    granted_at = models.DateTimeField(auto_now_add=True)
    granted_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_project_permissions",
    )
