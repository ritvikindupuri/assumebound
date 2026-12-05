"""Approval management with Slack integration."""
import boto3
import requests
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
from models import ApprovalRequest, ApprovalStatus, Tenant
from utils.crypto import generate_secure_token, compute_hash, verify_hash
from utils.config import config
from utils.exceptions import ApprovalRequiredError, ApprovalInvalidError


class ApprovalManager:
    """Manage approval requests with Slack notifications."""
    
    def __init__(self):
        self.dynamodb = boto3.resource('dynamodb')
        self.table = self.dynamodb.Table(config.APPROVALS_TABLE)
    
    def request_approval(
        self,
        tenant: Tenant,
        session_id: str,
        policy_summary: Dict[str, Any],
    ) -> ApprovalRequest:
        """Request approval for a credential request."""
        approval_id = generate_secure_token(32)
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
        
        return approval
    
    def approve_request(self, approval_id: str, approver: str) -> ApprovalRequest:
        """Approve a pending request."""
        approval = self._get_approval(approval_id)
        
        if not approval:
            raise ApprovalInvalidError("Approval not found")
        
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
    
    def deny_request(self, approval_id: str, denier: str) -> ApprovalRequest:
        """Deny a pending request."""
        approval = self._get_approval(approval_id)
        
        if not approval:
            raise ApprovalInvalidError("Approval not found")
        
        if approval.status != ApprovalStatus.PENDING:
            raise ApprovalInvalidError(f"Approval already processed: {approval.status}")
        
        approval.status = ApprovalStatus.DENIED
        approval.responded_at = datetime.utcnow()
        approval.responded_by = denier
        
        self._update_approval(approval)
        
        return approval
    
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
        
        self.table.put_item(Item=item)
    
    def _get_approval(self, approval_id: str) -> Optional[ApprovalRequest]:
        """Get approval request from DynamoDB."""
        try:
            response = self.table.get_item(Key={'approval_id': approval_id})
            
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
                ttl=item['ttl'],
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
        
        self.table.update_item(
            Key={'approval_id': approval.approval_id},
            UpdateExpression=update_expr,
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
        )
    
    def _update_approval_status(self, approval_id: str, status: ApprovalStatus) -> None:
        """Update approval status."""
        self.table.update_item(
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
