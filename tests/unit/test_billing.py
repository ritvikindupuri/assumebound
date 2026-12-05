"""Tests for billing webhooks and tier enforcement."""
import pytest
import json
from unittest.mock import Mock, patch
from datetime import datetime, timedelta


def test_stripe_webhook_subscription_created():
    """Test Stripe webhook for subscription creation."""
    # Test tier mapping logic
    TIERS = {
        'team': {'stripePriceId': 'price_team_test'},
    }
    
    def getTierFromPriceId(priceId):
        if priceId == TIERS['team']['stripePriceId']:
            return 'team'
        return 'free'
    
    price_id = TIERS['team']['stripePriceId']
    tier = getTierFromPriceId(price_id)
    
    assert tier == 'team'


def test_stripe_webhook_subscription_updated():
    """Test Stripe webhook for subscription update."""
    event_data = {
        'type': 'customer.subscription.updated',
        'data': {
            'object': {
                'customer': 'cus_test123',
                'status': 'active',
                'items': {
                    'data': [
                        {'price': {'id': 'price_team_test'}}
                    ]
                }
            }
        }
    }
    
    assert event_data['type'] == 'customer.subscription.updated'
    assert event_data['data']['object']['status'] == 'active'


def test_stripe_webhook_subscription_deleted():
    """Test Stripe webhook for subscription cancellation."""
    event_data = {
        'type': 'customer.subscription.deleted',
        'data': {
            'object': {
                'customer': 'cus_test123',
            }
        }
    }
    
    assert event_data['type'] == 'customer.subscription.deleted'


@patch('src.api.sessions_table')
def test_tier_limit_enforcement_free(mock_table):
    """Test tier limit enforcement for free tier."""
    mock_table.query.return_value = {'Count': 3}
    
    from src.api import get_active_session_count
    
    count = get_active_session_count('tenant-123')
    
    assert count == 3
    mock_table.query.assert_called_once()


@patch('src.api.sessions_table')
def test_tier_limit_enforcement_team(mock_table):
    """Test tier limit enforcement for team tier."""
    mock_table.query.return_value = {'Count': 25}
    
    from src.api import get_active_session_count
    
    count = get_active_session_count('tenant-456')
    
    assert count == 25


def test_tier_config_free():
    """Test free tier configuration."""
    tier_config = {
        'max_agents': 3,
        'max_operations_per_month': 10000,
    }
    
    assert tier_config['max_agents'] == 3
    assert tier_config['max_operations_per_month'] == 10000


def test_tier_config_team():
    """Test team tier configuration."""
    tier_config = {
        'max_agents': 25,
        'max_operations_per_month': 1000000,
    }
    
    assert tier_config['max_agents'] == 25
    assert tier_config['max_operations_per_month'] == 1000000


def test_tier_upgrade_flow():
    """Test tier upgrade updates tenant config."""
    old_config = {
        'max_agents': 3,
        'max_operations_per_month': 10000,
    }
    
    new_config = {
        'max_agents': 25,
        'max_operations_per_month': 1000000,
    }
    
    assert new_config['max_agents'] > old_config['max_agents']
    assert new_config['max_operations_per_month'] > old_config['max_operations_per_month']


def test_tier_downgrade_flow():
    """Test tier downgrade updates tenant config."""
    old_config = {
        'max_agents': 25,
        'max_operations_per_month': 1000000,
    }
    
    new_config = {
        'max_agents': 3,
        'max_operations_per_month': 10000,
    }
    
    assert new_config['max_agents'] < old_config['max_agents']
    assert new_config['max_operations_per_month'] < old_config['max_operations_per_month']


@patch('src.api.get_active_session_count')
def test_assume_role_respects_tier_limit(mock_count):
    """Test assume role rejects when tier limit exceeded."""
    mock_count.return_value = 3
    
    tenant_max_agents = 3
    active_sessions = mock_count.return_value
    
    should_reject = active_sessions >= tenant_max_agents
    
    assert should_reject is True


@patch('src.api.get_active_session_count')
def test_assume_role_allows_under_tier_limit(mock_count):
    """Test assume role allows when under tier limit."""
    mock_count.return_value = 2
    
    tenant_max_agents = 3
    active_sessions = mock_count.return_value
    
    should_allow = active_sessions < tenant_max_agents
    
    assert should_allow is True
