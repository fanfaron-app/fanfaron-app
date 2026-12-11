import pytest
from sqlalchemy import inspect

from fanfaron.admin import BackofficeView, ClientVersionAdmin, UserAdmin
from fanfaron.admin_labels import COLUMN_LABELS

VIEWS = BackofficeView.__subclasses__()


def _attributes(view):
    """The names of the attributes of a view's model."""
    return [attribute.key for attribute in inspect(view.model).attrs]


@pytest.mark.parametrize("view", VIEWS, ids=lambda view: view.__name__)
def test_every_column_has_a_name(view):
    """A new column gets a name in the shared table, not its attribute name."""
    attributes = _attributes(view)

    assert [name for name in attributes if name not in COLUMN_LABELS] == []


@pytest.mark.parametrize("view", VIEWS, ids=lambda view: view.__name__)
def test_no_two_columns_of_a_view_share_a_name(view):
    """Each column of a list or a form can be told from the others."""
    labels = [view()._column_labels[name] for name in _attributes(view)]

    assert len(labels) == len(set(labels))


def test_a_view_can_name_a_column_its_own_way():
    """The view's own name wins over the shared one."""
    assert ClientVersionAdmin()._column_labels["created_at"] == "First seen"
    assert UserAdmin()._column_labels["created_at"] == "Created"


def test_every_shared_name_is_used():
    """The table keeps no name for a column that is gone."""
    attributes = {name for view in VIEWS for name in _attributes(view)}

    assert set(COLUMN_LABELS) - attributes == set()
