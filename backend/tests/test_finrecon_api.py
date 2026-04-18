"""
FinRecon SaaS API Tests
Tests for:
- Health and version endpoints
- Subscription plans API
- Authentication (register, login, me)
- Subscription management (me, checkout, status, history)
- Dashboard and history endpoints
- Team management
"""
import pytest
import requests
import os
import uuid

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')
if not BASE_URL:
    raise ValueError("REACT_APP_BACKEND_URL environment variable is required")

# Test credentials from test_credentials.md
SUPER_ADMIN_EMAIL = "admin@finrecon.in"
SUPER_ADMIN_PASSWORD = "FinReconSuper#2026"
DEMO_EMAIL = "demo@finrecon.in"
DEMO_PASSWORD = "Demo@Pass2026"


@pytest.fixture(scope="module")
def api_client():
    """Shared requests session"""
    session = requests.Session()
    session.headers.update({"Content-Type": "application/json"})
    return session


@pytest.fixture(scope="module")
def demo_token(api_client):
    """Get authentication token for demo user"""
    response = api_client.post(f"{BASE_URL}/api/auth/login", json={
        "email": DEMO_EMAIL,
        "password": DEMO_PASSWORD
    })
    if response.status_code == 200:
        return response.json().get("token")
    pytest.skip("Demo user authentication failed - skipping authenticated tests")


@pytest.fixture(scope="module")
def authenticated_client(api_client, demo_token):
    """Session with auth header"""
    api_client.headers.update({"Authorization": f"Bearer {demo_token}"})
    return api_client


class TestHealthAndVersion:
    """Health check and version endpoints"""
    
    def test_health_endpoint(self, api_client):
        """GET /api/health returns healthy status"""
        response = api_client.get(f"{BASE_URL}/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data.get("status") == "healthy"
        print(f"✓ Health check passed: {data}")
    
    def test_version_endpoint(self, api_client):
        """GET /api/version returns FinRecon + 3.0 (SaaS)"""
        response = api_client.get(f"{BASE_URL}/api/version")
        assert response.status_code == 200
        data = response.json()
        assert data.get("name") == "FinRecon"
        assert "3.0" in data.get("version", "")
        assert "SaaS" in data.get("version", "")
        assert "modules" in data
        print(f"✓ Version check passed: {data}")


class TestSubscriptionPlans:
    """Subscription plans API tests"""
    
    def test_get_plans(self, api_client):
        """GET /api/subscription/plans returns 3 plans with features and pricing"""
        response = api_client.get(f"{BASE_URL}/api/subscription/plans")
        assert response.status_code == 200
        data = response.json()
        
        plans = data.get("plans", [])
        assert len(plans) == 3, f"Expected 3 plans, got {len(plans)}"
        
        plan_ids = [p["id"] for p in plans]
        assert "starter" in plan_ids
        assert "professional" in plan_ids
        assert "ca_firm" in plan_ids
        
        # Verify each plan has required fields
        for plan in plans:
            assert "id" in plan
            assert "name" in plan
            assert "monthly" in plan
            assert "annual" in plan
            assert "features" in plan
            assert isinstance(plan["features"], list)
            assert len(plan["features"]) > 0
        
        # Verify pricing
        starter = next(p for p in plans if p["id"] == "starter")
        professional = next(p for p in plans if p["id"] == "professional")
        ca_firm = next(p for p in plans if p["id"] == "ca_firm")
        
        assert starter["monthly"] == 1499.0
        assert professional["monthly"] == 3999.0
        assert ca_firm["monthly"] == 9999.0
        
        print(f"✓ Plans API passed: {[p['id'] for p in plans]}")


class TestAuthentication:
    """Authentication endpoint tests"""
    
    def test_login_demo_user(self, api_client):
        """POST /api/auth/login with demo credentials returns token + user"""
        response = api_client.post(f"{BASE_URL}/api/auth/login", json={
            "email": DEMO_EMAIL,
            "password": DEMO_PASSWORD
        })
        assert response.status_code == 200
        data = response.json()
        
        assert data.get("ok") == True
        assert "token" in data
        assert "user" in data
        assert data["user"]["email"] == DEMO_EMAIL
        assert data["user"]["role"] == "company_admin"
        print(f"✓ Demo login passed: {data['user']['email']}")
    
    def test_login_invalid_credentials(self, api_client):
        """POST /api/auth/login with wrong credentials returns 401"""
        response = api_client.post(f"{BASE_URL}/api/auth/login", json={
            "email": "wrong@example.com",
            "password": "wrongpassword"
        })
        assert response.status_code == 401
        print("✓ Invalid login correctly rejected")
    
    def test_register_new_user(self, api_client):
        """POST /api/auth/register creates new company+admin, auto-logs-in"""
        unique_email = f"test+{uuid.uuid4().hex[:8]}@finrecon.in"
        response = api_client.post(f"{BASE_URL}/api/auth/register", json={
            "name": "Test User",
            "email": unique_email,
            "password": "TestPass123!",
            "company_name": "Test Company Ltd"
        })
        assert response.status_code == 200
        data = response.json()
        
        assert data.get("ok") == True
        assert "token" in data, "Registration should return token for auto-login"
        assert "user" in data, "Registration should return user object"
        assert data["user"]["email"] == unique_email
        assert "14-day" in data.get("message", "").lower() or "trial" in data.get("message", "").lower()
        print(f"✓ Registration passed: {unique_email}")
    
    def test_me_endpoint(self, authenticated_client):
        """GET /api/auth/me with Bearer token returns user info"""
        response = authenticated_client.get(f"{BASE_URL}/api/auth/me")
        assert response.status_code == 200
        data = response.json()
        
        assert "id" in data
        assert "email" in data
        assert "name" in data
        assert "role" in data
        assert data["email"] == DEMO_EMAIL
        print(f"✓ Me endpoint passed: {data['name']}")
    
    def test_me_without_token(self, api_client):
        """GET /api/auth/me without token returns 401"""
        # Create a fresh session without auth
        fresh_session = requests.Session()
        response = fresh_session.get(f"{BASE_URL}/api/auth/me")
        assert response.status_code == 401
        print("✓ Unauthenticated /me correctly rejected")


class TestSubscriptionManagement:
    """Subscription management tests"""
    
    def test_subscription_me(self, authenticated_client):
        """GET /api/subscription/me returns subscription with trialing status"""
        response = authenticated_client.get(f"{BASE_URL}/api/subscription/me")
        assert response.status_code == 200
        data = response.json()
        
        assert "plan_id" in data
        assert "status" in data
        assert "trialing" in data
        assert "active" in data
        
        # Demo user should be on trial
        if data.get("trialing"):
            assert data["plan_id"] == "professional" or data["status"] == "trialing"
        
        print(f"✓ Subscription me passed: plan={data['plan_id']}, status={data['status']}")
    
    def test_subscription_checkout(self, authenticated_client):
        """POST /api/subscription/checkout returns Stripe URL and creates transaction"""
        response = authenticated_client.post(f"{BASE_URL}/api/subscription/checkout", json={
            "plan_id": "professional",
            "cycle": "monthly",
            "origin_url": "https://convert-subs.preview.emergentagent.com"
        })
        assert response.status_code == 200
        data = response.json()
        
        assert "url" in data, "Checkout should return Stripe URL"
        assert "session_id" in data, "Checkout should return session_id"
        assert data["url"].startswith("https://"), "URL should be HTTPS"
        
        # Store session_id for status check
        TestSubscriptionManagement.checkout_session_id = data["session_id"]
        print(f"✓ Checkout passed: session_id={data['session_id'][:20]}...")
    
    def test_subscription_status(self, authenticated_client):
        """GET /api/subscription/status/{session_id} returns status"""
        session_id = getattr(TestSubscriptionManagement, 'checkout_session_id', None)
        if not session_id:
            pytest.skip("No checkout session to check")
        
        response = authenticated_client.get(f"{BASE_URL}/api/subscription/status/{session_id}")
        assert response.status_code == 200
        data = response.json()
        
        # Status should be processing, paid, or expired
        assert "status" in data
        assert data["status"] in ["processing", "paid", "expired", "initiated"]
        assert "plan_id" in data
        print(f"✓ Status check passed: status={data['status']}")
    
    def test_subscription_history(self, authenticated_client):
        """GET /api/subscription/history returns history array"""
        response = authenticated_client.get(f"{BASE_URL}/api/subscription/history")
        assert response.status_code == 200
        data = response.json()
        
        assert "history" in data
        assert isinstance(data["history"], list)
        
        # If there are transactions, verify structure
        if len(data["history"]) > 0:
            txn = data["history"][0]
            assert "session_id" in txn
            assert "plan_id" in txn
            assert "status" in txn
        
        print(f"✓ History passed: {len(data['history'])} transactions")


class TestDashboardAndHistory:
    """Dashboard and history endpoint tests"""
    
    def test_dashboard(self, authenticated_client):
        """GET /api/dashboard returns dashboard data"""
        response = authenticated_client.get(f"{BASE_URL}/api/dashboard")
        assert response.status_code == 200
        data = response.json()
        
        # Dashboard should have bank, payment, gst sections (may be null for new users)
        # Just verify it returns valid JSON
        assert isinstance(data, dict)
        print(f"✓ Dashboard passed: keys={list(data.keys())}")
    
    def test_history_bank(self, authenticated_client):
        """GET /api/history/bank returns runs array"""
        response = authenticated_client.get(f"{BASE_URL}/api/history/bank")
        assert response.status_code == 200
        data = response.json()
        
        assert "runs" in data
        assert isinstance(data["runs"], list)
        print(f"✓ Bank history passed: {len(data['runs'])} runs")
    
    def test_history_payment(self, authenticated_client):
        """GET /api/history/payment returns runs array"""
        response = authenticated_client.get(f"{BASE_URL}/api/history/payment")
        assert response.status_code == 200
        data = response.json()
        
        assert "runs" in data
        assert isinstance(data["runs"], list)
        print(f"✓ Payment history passed: {len(data['runs'])} runs")
    
    def test_history_gst(self, authenticated_client):
        """GET /api/history/gst returns runs array"""
        response = authenticated_client.get(f"{BASE_URL}/api/history/gst")
        assert response.status_code == 200
        data = response.json()
        
        assert "runs" in data
        assert isinstance(data["runs"], list)
        print(f"✓ GST history passed: {len(data['runs'])} runs")


class TestTeamManagement:
    """Team management tests"""
    
    def test_list_users(self, authenticated_client):
        """GET /api/auth/users returns users list"""
        response = authenticated_client.get(f"{BASE_URL}/api/auth/users")
        assert response.status_code == 200
        data = response.json()
        
        assert "users" in data
        assert isinstance(data["users"], list)
        print(f"✓ List users passed: {len(data['users'])} users")
    
    def test_create_team_member(self, authenticated_client):
        """POST /api/auth/users creates a team member"""
        unique_email = f"test_team+{uuid.uuid4().hex[:8]}@finrecon.in"
        response = authenticated_client.post(f"{BASE_URL}/api/auth/users", json={
            "name": "Test Team Member",
            "email": unique_email,
            "password": "TeamPass123!",
            "role": "viewer"
        })
        assert response.status_code == 200
        data = response.json()
        
        assert data.get("ok") == True
        print(f"✓ Create team member passed: {unique_email}")


class TestInvalidPlanCheckout:
    """Test error handling for invalid checkout requests"""
    
    def test_checkout_invalid_plan(self, authenticated_client):
        """POST /api/subscription/checkout with invalid plan returns 400"""
        response = authenticated_client.post(f"{BASE_URL}/api/subscription/checkout", json={
            "plan_id": "invalid_plan",
            "cycle": "monthly",
            "origin_url": "https://convert-subs.preview.emergentagent.com"
        })
        assert response.status_code == 400
        print("✓ Invalid plan checkout correctly rejected")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
