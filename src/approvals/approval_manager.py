"""Approval management with Slack integration."""
import boto3
import requests
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
from models import ApprovalRequest, ApprovalStatus, Tenant
from utils.crypto import generate_secure_token, compute_hash
from utils.config import config
from utils.exceptions import ApprovalInvalidError, AuthorizationError


class ApprovalManager:
    """Manage approval requests with Slack notifications."""
    
    def _table(self):
        return boto3.resource('dynamodb').Table(config.APPROVALS_TABLE)
    
    def request_approval(
        self,
        tenant: Tenant,
        session_id: str,
        policy_summary: Dict[str, Any],
        requested_by: Optional[str] = None,
    ) -> ApprovalRequest:
        """Request approval for a credential request.

        The stored hash is the compiled policy hash when the caller supplies
        one. check_approval compares that same value, so a swapped policy
        cannot reuse the approval.
        """
        approval_id = generate_secure_token(32)
        request_hash = policy_summary.get('policy_hash')
        if not isinstance(request_hash, str) or not request_hash:
            request_hash = compute_hash(policy_summary)
        
        now = datetime.utcnow()
        expires_at = now + timedelta(seconds=config.MAX_APPROVAL_AGE)
        
        approval = ApprovalRequest(
            approval_id=approval_id,
            tenant_id=tenant.tenant_id,
            session_id=session_id,
            request_hash=request_hash,
            policy_summary=policy_summary,
            status=ApprovalStatus.PENDING,
            created_at=now,
            expires_at=expires_at,
            responded_at=None,
            responded_by=None,
            requested_by=requested_by,
            ttl=int(expires_at.timestamp()),
        )
        
        self._store_approval(approval)
        
        if tenant.slack_webhook_url:
            self._send_slack_notification(tenant, approval)
        
        return approval
    
    def check_approval(self, approval_id: str, request_hash: str) -> ApprovalRequest:
        """Check if approval is granted and matches request hash."""
        approval = self._get_approval(approval_id)
        
        if not approval:
            raise ApprovalInvalidError("Approval not found")
        
        if approval.status != ApprovalStatus.APPROVED:
            raise ApprovalInvalidError(f"Approval not granted: {approval.status}")
        
        if datetime.utcnow() > approval.expires_at:
            self._update_approval_status(approval_id, ApprovalStatus.EXPIRED)
            raise ApprovalInvalidError("Approval expired")
        
        if approval.request_hash != request_hash:
            raise ApprovalInvalidError("Request hash mismatch")
        
        self._update_approval_status(approval_id, ApprovalStatus.USED)
        approval.status = ApprovalStatus.USED
        return approval
    
    def get_approval(self, approval_id: str) -> Optional[ApprovalRequest]:
        """Load an approval request."""
        return self._get_approval(approval_id)

    def approve_request(
        self,
        approval_id: str,
        approver: str,
        authorized_approvers: Optional[list] = None,
    ) -> ApprovalRequest:
        """Approve a pending request.

        The approver must be on the tenant allowlist and must not be the
        identity that requested the credentials.
        """
        approval = self._get_approval(approval_id)
        
        if not approval:
            raise ApprovalInvalidError("Approval not found")

        self._assert_authorized(approval, approver, authorized_approvers)
        
        if approval.status != ApprovalStatus.PENDING:
            raise ApprovalInvalidError(f"Approval already processed: {approval.status}")
        
        if datetime.utcnow() > approval.expires_at:
            self._update_approval_status(approval_id, ApprovalStatus.EXPIRED)
            raise ApprovalInvalidError("Approval expired")
        
        approval.status = ApprovalStatus.APPROVED
        approval.responded_at = datetime.utcnow()
        approval.responded_by = approver
        
        self._update_approval(approval)
        
        return approval
    
    def deny_request(
        self,
        approval_id: str,
        denier: str,
        authorized_approvers: Optional[list] = None,
    ) -> ApprovalRequest:
        """Deny a pending request."""
        approval = self._get_approval(approval_id)
        
        if not approval:
            raise ApprovalInvalidError("Approval not found")

        self._assert_authorized(approval, denier, authorized_approvers)
        
        if approval.status != ApprovalStatus.PENDING:
            raise ApprovalInvalidError(f"Approval already processed: {approval.status}")
        
        approval.status = ApprovalStatus.DENIED
        approval.responded_at = datetime.utcnow()
        approval.responded_by = denier
        
        self._update_approval(approval)
        
        return approval

    def _assert_authorized(
        self,
        approval: ApprovalRequest,
        actor: str,
        authorized_approvers: Optional[list],
    ) -> None:
        """Require a different, explicitly authorized approver."""
        if not actor or actor == 'unknown':
            raise AuthorizationError("Authenticated approver identity required")
        if approval.requested_by and actor == approval.requested_by:
            raise AuthorizationError("Requester cannot approve or deny their own request")
        allowed = list(authorized_approvers or [])
        if actor not in allowed:
            raise AuthorizationError("Approver is not authorized for this tenant")
    
    def _store_approval(self, approval: ApprovalRequest) -> None:
        """Store approval request in DynamoDB."""
        import json
        item = {
            'approval_id': approval.approval_id,
            'tenant_id': approval.tenant_id,
            'session_id': approval.session_id,
            'request_hash': approval.request_hash,
            'policy_summary': json.dumps(approval.policy_summary),
            'status': approval.status.value,
            'created_at': approval.created_at.isoformat(),
            'expires_at': approval.expires_at.isoformat(),
            'ttl': approval.ttl,
        }
        if approval.requested_by:
            item['requested_by'] = approval.requested_by
        
        self._table().put_item(Item=item)
    
    def _get_approval(self, approval_id: str) -> Optional[ApprovalRequest]:
        """Get approval request from DynamoDB."""
        try:
            response = self._table().get_item(Key={'approval_id': approval_id})
            
            if 'Item' not in response:
                return None
            
            item = response['Item']
            
            import json
            return ApprovalRequest(
                approval_id=item['approval_id'],
                tenant_id=item['tenant_id'],
                session_id=item['session_id'],
                request_hash=item['request_hash'],
                policy_summary=json.loads(item['policy_summary']),
                status=ApprovalStatus(item['status']),
                created_at=datetime.fromisoformat(item['created_at']),
                expires_at=datetime.fromisoformat(item['expires_at']),
                responded_at=datetime.fromisoformat(item['responded_at']) if item.get('responded_at') else None,
                responded_by=item.get('responded_by'),
                requested_by=item.get('requested_by'),
                ttl=int(item['ttl']),
            )
        except Exception:
            return None
    
    def _update_approval(self, approval: ApprovalRequest) -> None:
        """Update approval request in DynamoDB."""
        update_expr = 'SET #status = :status'
        expr_values = {':status': approval.status.value}
        expr_names = {'#status': 'status'}
        
        if approval.responded_at:
            update_expr += ', responded_at = :responded_at'
            expr_values[':responded_at'] = approval.responded_at.isoformat()
        
        if approval.responded_by:
            update_expr += ', responded_by = :responded_by'
            expr_values[':responded_by'] = approval.responded_by
        
        self._table().update_item(
            Key={'approval_id': approval.approval_id},
            UpdateExpression=update_expr,
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
        )
    
    def _update_approval_status(self, approval_id: str, status: ApprovalStatus) -> None:
        """Update approval status."""
        self._table().update_item(
            Key={'approval_id': approval_id},
            UpdateExpression='SET #status = :status',
            ExpressionAttributeNames={'#status': 'status'},
            ExpressionAttributeValues={':status': status.value},
        )
    
    def _send_slack_notification(self, tenant: Tenant, approval: ApprovalRequest) -> None:
        """Send Slack notification for approval request."""
        import json
        
        actions = approval.policy_summary.get('actions', [])
        resources = approval.policy_summary.get('resources', [])
        
        message = {
            'text': f'🔐 AssumeBound Approval Request for {tenant.name}',
            'blocks': [
                {
                    'type': 'header',
                    'text': {
                        'type': 'plain_text',
                        'text': '🔐 Credential Access Request',
                    },
                },
                {
                    'type': 'section',
                    'fields': [
                        {
                            'type': 'mrkdwn',
                            'text': f'*Tenant:*\n{tenant.name}',
                        },
                        {
                            'type': 'mrkdwn',
                            'text': f'*Session ID:*\n`{approval.session_id[:16]}...`',
                        },
                        {
                            'type': 'mrkdwn',
                            'text': f'*Actions:*\n{len(actions)} action(s)',
                        },
                        {
                            'type': 'mrkdwn',
                            'text': f'*Resources:*\n{len(resources)} resource(s)',
                        },
                    ],
                },
                {
                    'type': 'section',
                    'text': {
                        'type': 'mrkdwn',
                        'text': f'*Approval ID:*\n`{approval.approval_id}`',
                    },
                },
                {
                    'type': 'section',
                    'text': {
                        'type': 'mrkdwn',
                        'text': f'*Request Hash:*\n`{approval.request_hash}`',
                    },
                },
                {
                    'type': 'context',
                    'elements': [
                        {
                            'type': 'mrkdwn',
                            'text': f'Expires: <!date^{int(approval.expires_at.timestamp())}^{{time}}|{approval.expires_at.isoformat()}>',
                        },
                    ],
                },
            ],
        }
        
        try:
            response = requests.post(
                tenant.slack_webhook_url,
                json=message,
                timeout=5,
            )
            response.raise_for_status()
        except Exception:
            pass
