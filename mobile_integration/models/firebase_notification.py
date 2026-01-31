import json
import os
import requests
import google.auth
import google.auth.transport.requests
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class FirebaseNotification(models.Model):
    _name = 'firebase.notification'
    _description = 'Firebase Notification'

    title = fields.Char(string="Notification Title", required=True)
    body = fields.Text(string="Notification Body", required=True)
    device_token = fields.Char(string="Device Token", required=True)
    extra_data = fields.Text(string="Extra Data (JSON Format)")
    status = fields.Selection([
        ('pending', 'Pending'),
        ('sent', 'Sent'),
        ('failed', 'Failed')
    ], string="Status", default='pending')
    response_message = fields.Text(string="Response Message")

    # Service account JSON file path
    service_account_file = "/home/zizo/odoo18/custom_addons/beyond_manager/data/beyond-manager.json"

    # Firebase project ID (update to your actual project ID)
    project_id = "beyond-manager"

    @api.model
    def build_message(self, device_token, title, body, extra_data=None):
        """
        Construct the notification message payload for Android and iOS.
        """
        try:
            data_payload = json.loads(extra_data) if extra_data else {}
        except json.JSONDecodeError:
            data_payload = {}

        return {
            "message": {
                "token": device_token,
                "notification": {
                    "title": title,
                    "body": body
                },
                "data": data_payload,
                "android": {
                    "priority": "high",
                    "notification": {
                        "title": title,
                        "body": body,
                        "sound": "default"
                    }
                },
                "apns": {
                    "headers": {
                        "apns-priority": "10",
                        "apns-push-type": "alert"
                    },
                    "payload": {
                        "aps": {
                            "alert": {
                                "title": title,
                                "body": body
                            },
                            "sound": "default"
                        }
                    }
                }
            }
        }

    def get_access_token(self):
        """
        Retrieve an access token using Firebase Admin SDK service account.
        """
        try:
            if not os.path.exists(self.service_account_file):
                raise ValidationError(_("Firebase service account file not found! Check the path."))

            credentials, _ = google.auth.load_credentials_from_file(
                self.service_account_file,
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            request = google.auth.transport.requests.Request()
            credentials.refresh(request)
            return credentials.token
        except Exception as e:
            raise ValidationError(_("Failed to retrieve Firebase Access Token: %s") % str(e))

    def send_firebase_notification(self):
        """
        Send notification to Firebase using HTTP v1 API.
        """
        for record in self:
            try:
                access_token = self.get_access_token()
                headers = {
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json; UTF-8"
                }
                url = f"https://fcm.googleapis.com/v1/projects/{self.project_id}/messages:send"

                # Build the notification message
                message = self.build_message(record.device_token, record.title, record.body, record.extra_data)

                response = requests.post(url, headers=headers, data=json.dumps(message))

                if response.status_code == 200:
                    record.write({
                        'status': 'sent',
                        'response_message': response.json()
                    })
                else:
                    record.write({
                        'status': 'failed',
                        'response_message': f"Error {response.status_code}: {response.text}"
                    })
            except Exception as e:
                record.write({
                    'status': 'failed',
                    'response_message': str(e)
                })
                raise ValidationError(_("Failed to send Firebase Notification: %s") % str(e))
