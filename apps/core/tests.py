from django.urls import reverse
from pytest_django.asserts import assertContains, assertTemplateUsed


def test_home_url():
    assert reverse('core:home') == '/'


def test_home_status_code(client):
    response = client.get(reverse('core:home'))
    assert response.status_code == 200


def test_home_template(client):
    response = client.get(reverse('core:home'))
    assertTemplateUsed(response, 'core/home.html')


def test_home_base_template(client):
    response = client.get(reverse('core:home'))
    assertTemplateUsed(response, 'base.html')


def test_home_title(client):
    response = client.get(reverse('core:home'))
    assertContains(response, '<h1>PigmentForge</h1>', html=True)


def test_home_slogan(client):
    response = client.get(reverse('core:home'))
    assertContains(response, 'Master your painting arsenal.')
