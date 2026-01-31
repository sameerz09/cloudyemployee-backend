from odoo import models, fields, api
from odoo.exceptions import ValidationError


class FirebaseNotificationWizard(models.TransientModel):
    _name = 'firebase.notification.wizard'
    _description = 'Send Firebase Notification Wizard'

    message = fields.Char(string="Message", required=True)

    def action_send_notification(self):
        """
        Send Firebase Notification to the selected user
        """
        user = self.env['user.management'].browse(self._context.get('active_id'))
        if not user.mobile_token:
            raise ValidationError("User does not have a valid mobile token!")

        # Create Firebase Notification
        notification = self.env['firebase.notification'].create({
            'title': "Notification from Odoo",
            'body': self.message,
            'device_token': user.mobile_token
        })
        notification.send_firebase_notification()

        return {'type': 'ir.actions.act_window_close'}
