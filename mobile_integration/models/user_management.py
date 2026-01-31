from odoo import models, fields, api,exceptions,_
from odoo.http import request
import logging
import base64
_logger = logging.getLogger(__name__)
class UserManagement(models.Model):
    _name = 'user.management'
    _description = 'User Management'

    name = fields.Char(string="Full Name", required=True)
    mobile = fields.Char(string="Mobile", required=True)
    email = fields.Char(string="Email", required=True, unique=True)
    password = fields.Char(string="Password", required=True)
    mobile_token = fields.Char(string="Mobile Token")
    employee_id = fields.Many2one('hr.employee', string="Related Employee")
    contract_id = fields.Many2one(
        'hr.contract',
        string="Contract",
        help="Employee contract associated with this user"
    )
    related_company_ids = fields.Many2many(
        'res.company',
        'user_management_company_rel',
        'user_id',
        'company_id',
        string="Related Companies",
        help="Odoo companies associated with this user"
    )
    role = fields.Selection([
        ('user', 'User'),
        ('manager', 'Manager'),
        ('ceo', 'CEO'),
        ('admin', 'Admin')
    ], string="Role", default='user', required=False)

    @api.model
    def create(self, vals):
        """ Ensure an employee is assigned to only one user. """
        if vals.get('employee_id'):
            existing_user = self.search([('employee_id', '=', vals['employee_id'])], limit=1)
            if existing_user:
                raise exceptions.ValidationError("This employee is already assigned to another user.")

        return super(UserManagement, self).create(vals)

    def write(self, vals):
        """ Ensure an employee is assigned to only one user when updating records. """
        if vals.get('employee_id'):
            for record in self:
                existing_user = self.search([
                    ('employee_id', '=', vals['employee_id']),
                    ('id', '!=', record.id)  # Exclude current record to allow updates
                ], limit=1)
                if existing_user:
                    raise exceptions.ValidationError("This employee is already assigned to another user.")

        return super(UserManagement, self).write(vals)

    def action_open_firebase_wizard(self):
        """Open Firebase Notification Wizard"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Send Firebase Notification',
            'res_model': 'firebase.notification.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_user_id': self.id}
        }

    @api.model
    def get_all_categories(self, params, headers):
        """Return only the names of all Odoo product categories"""
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        categories = self.env['product.category'].sudo().search([])
        category_list = [cat.name for cat in categories]

        return request.make_json_response(
            data={'categories': category_list},
            status=200
        )



    @api.model
    def validate_auth(self, params):
        """Validate client_key and client_secret using muk_rest.oauth2"""
        client_key = params.get('client_key')
        client_secret = params.get('client_secret')

        if not client_key or not client_secret:
            _logger.warning("Missing client_key or client_secret in params: %s", params.keys())
            return False

        # Search for active OAuth2 record
        auth2 = self.env['muk_rest.oauth2'].sudo().search([
            ('client_id', '=', client_key),
            ('client_secret', '=', client_secret),
            ('active', '=', True)
        ], limit=1)
        
        if not auth2:
            _logger.warning("OAuth2 credentials not found. client_key: %s, Found records: %s", 
                          client_key, self.env['muk_rest.oauth2'].sudo().search([]).mapped('client_id'))
        
        return bool(auth2)

    @api.model
    def authenticate_user(self, params, headers):
        """Authenticate user and return user details"""

        # Validate required parameters
        required_params = ['email', 'password', 'mobile_token', 'client_key', 'client_secret']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        # Search for user by email
        user = self.sudo().search([('email', '=', params.get('email'))], limit=1)
        if not user or user.password != params.get('password'):
            return request.make_json_response(
                data={'error': 'Invalid email or password!'}, status=401
            )

        # Update mobile token
        user.sudo().write({'mobile_token': params.get('mobile_token')})

        # Get user role from the model field
        role = user.role or "user"
        is_admin = (role == "admin")
        is_ceo = (role == "ceo")

        # Success response
        return request.make_json_response(
            data={
                "user_id": user.id,
                "full_name": user.name,
                "mobile": user.mobile,
                "role": role,
                "is_admin": is_admin,
                "is_ceo": is_ceo
            },
            status=200
        )

    @api.model
    def get_sales_consultant_events(self, params, headers):
        """Fetch events where sales_consultant_id (res.users) matches the user’s related employee"""

        # Validate required parameters
        required_params = ['client_key', 'client_secret', 'user_id']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client authentication
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        user = self.sudo().search([('id', '=', params.get('user_id'))], limit=1)
        if not user:
            return request.make_json_response(
                data={'error': 'Invalid user ID!'}, status=404
            )

        if not user.employee_id:
            return request.make_json_response(
                data={'error': 'User is not linked to an employee!'}, status=404
            )

        google_integration = self.env['google.integrations']

        # Fetch events where sales_consultant_id = related user's ID
        events = self.env['calendar.event'].sudo().search([
            ('sales_consultant_employee_id', '=', user.employee_id.id)
        ])

        event_list = []
        for event in events:
            # Build the address parts without duplicating city, state, or zip code if already in street_address.
            address_parts = []
            if event.street_address:
                address_parts.append(event.street_address)
                street_lower = event.street_address.lower()
            else:
                street_lower = ""

            if event.city:
                if event.city.lower() not in street_lower:
                    address_parts.append(event.city)

            if event.state:
                if event.state.lower() not in street_lower:
                    address_parts.append(event.state)

            if event.zip_code:
                if event.zip_code.lower() not in street_lower:
                    address_parts.append(event.zip_code)

            # Join the parts to form the final address
            address = ', '.join(address_parts)

            # Retrieve coordinates if address is not empty
            latitude, longitude = (None, None)
            if address:
                latitude, longitude = google_integration.get_coordinates(address)

            event_list.append({
                'id': event.id,
                'contact_name': event.name,
                'address': event.street_address or '',
                'city': event.city or '',
                'state': event.state or '',
                'zip_code': event.zip_code or '',
                'lat': latitude,
                'lon': longitude,
                'start': event.start,
                'sales_consultant_notes': event.sales_consultant_notes or '',
                'appointment_outcome': event.appointment_outcome or '',
                'audio_files': [{
                    'creation_date': audio.creation_date,
                    'duration': audio.duration,
                    'file': audio.file  # Base64 encoded file
                } for audio in event.sales_audio_ids]
            })

        # Include the length of the event list
        return request.make_json_response(
            data={
                'count': len(event_list),
                'events': event_list
            },
            status=200
        )

    @api.model
    def update_calendar_event(self, params, headers):
        """Update a calendar event with sales consultant notes, appointment outcome, and an audio file"""

        # Validate required parameters
        required_params = ['client_key', 'client_secret', 'calendar_event_id']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client authentication
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        # Get the event by ID
        event_id = int(params.get('calendar_event_id'))
        event = self.env['calendar.event'].sudo().browse(event_id)

        if not event or not event.exists():
            return request.make_json_response(
                data={'error': 'Calendar event not found!'}, status=404
            )

        # Fields to update
        update_values = {}

        # Update sales consultant notes if provided
        if 'sales_consultant_notes' in params:
            update_values['sales_consultant_notes'] = params.get('sales_consultant_notes')

        # Update appointment outcome if provided
        if 'appointment_outcome' in params:
            valid_outcomes = dict(self.env['calendar.event'].sudo()._fields['appointment_outcome'].selection).keys()
            outcome_value = params.get('appointment_outcome')

            if outcome_value in valid_outcomes:
                update_values['appointment_outcome'] = outcome_value
            else:
                return request.make_json_response(
                    data={'error': 'Invalid appointment_outcome value!'}, status=400
                )

        # Apply updates to the calendar event
        if update_values:
            event.sudo().write(update_values)

        # Add an audio file if provided
        if 'file' in params and 'duration' in params:
            try:
                file_data = base64.b64decode(params.get('file'))
            except Exception as e:
                return request.make_json_response(
                    data={'error': 'Invalid Base64 file!'}, status=400
                )

            self.env['sales.consultant.audio'].sudo().create({
                'appointment_id': event.id,
                'file': params.get('file'),  # Base64-encoded file
                'duration': params.get('duration'),
            })

        return request.make_json_response(
            data={'message': 'Calendar event updated successfully!'}, status=200
        )

    @api.model
    def get_static_selection_fields(self, params, headers):
        """Validate authentication and return static selection fields data"""
        try:
            # Validate required authentication parameters
            required_params = ['client_key', 'client_secret']
            for param in required_params:
                if not params.get(param):
                    return request.make_json_response(
                        data={'error': f'{param} is required!'}, status=400
                    )

            # Validate authentication
            if not self.validate_auth(params):
                return request.make_json_response(
                    data={'error': 'Authentication failed!'}, status=401
                )

            # Fetch selection fields
            selection_fields = {
                "appointment_outcome": dict(self.env['calendar.event'].sudo()._fields['appointment_outcome'].selection),
                "proposal_eta": dict(self.env['design'].sudo()._fields['proposal_eta'].selection),
                "discounts": dict(self.env['design'].sudo()._fields['discounts'].selection),
                "rate_type": dict(self.env['design'].sudo()._fields['rate_type'].selection),
                "reroof": dict(self.env['project.project'].sudo()._fields['reroof'].selection),
                "mount": dict(self.env['project.project'].sudo()._fields['mount'].selection),
                "hoa": dict(self.env['project.project'].sudo()._fields['hoa'].selection),
                "gated_access": dict(self.env['project.project'].sudo()._fields['gated_access'].selection),
                "battery": dict(self.env['project.project'].sudo()._fields['battery'].selection),
                "utility_bill_holder": dict(
                    self.env['project.project'].sudo()._fields['utility_bill_holder'].selection),
                "finance_type": dict(self.env['project.project'].sudo()._fields['finance_type'].selection),
                "installer": dict(self.env['project.project'].sudo()._fields['installer'].selection),
                "lead_origin": dict(self.env['project.project'].sudo()._fields['lead_origin'].selection),
                "requested_site_survey_date": dict(
                    self.env['project.project'].sudo()._fields['requested_site_survey_date'].selection),
            }

            return request.make_json_response(
                data=selection_fields,
                status=200
            )
        except Exception as e:
            return request.make_json_response(
                data={'error': f'An unexpected error occurred: {str(e)}'}, status=500
            )

    @api.model
    def create_design(self, params, headers):
        """Create a new design and associate it with a calendar event"""
        try:
            # Validate required parameters
            required_params = ['client_key', 'client_secret', 'calendar_event_id', 'design_name']
            for param in required_params:
                if not params.get(param):
                    return request.make_json_response(
                        data={'error': _('%s is required!') % param}, status=400
                    )

            # Validate client authentication
            if not self.validate_auth(params):
                return request.make_json_response(
                    data={'error': _('Authentication failed!')}, status=401
                )

            # Get the calendar event by ID
            try:
                event_id = int(params.get('calendar_event_id'))
            except ValueError:
                return request.make_json_response(
                    data={'error': _('Invalid calendar_event_id value!')}, status=400
                )

            event = self.env['calendar.event'].sudo().browse(event_id)
            if not event or not event.exists():
                return request.make_json_response(
                    data={'error': _('Calendar event not found!')}, status=404
                )

            # Prepare values for design creation
            design_vals = {
                field: params.get(field, False) for field in [
                    'design_name', 'first_name', 'last_name', 'phone_number', 'email',
                    'city', 'state', 'zip_code', 'utility_provider','rate_type',
                    'proposal_eta', 'discounts',
                    'proposal_notes', 'design_link'
                ]
            }

            if 'usage' in request.httprequest.files:
                uploaded_file = request.httprequest.files['usage']
                design_vals['usage'] = base64.b64encode(uploaded_file.read()).decode(
                    'utf-8') if uploaded_file else False

            # Numeric fields - ensure proper conversion
            int_fields = ['sales_consultant_id', 'designer_id', 'average_bill']
            float_fields = [
                'january', 'february', 'march', 'april', 'may', 'june',
                'july', 'august', 'september', 'october', 'november', 'december'
            ]

            for field in int_fields:
                design_vals[field] = int(params.get(field)) if params.get(field) and str(
                    params.get(field)).isdigit() else False

            for field in float_fields:
                try:
                    design_vals[field] = float(params.get(field)) if params.get(field) else 0.0
                except ValueError:
                    return request.make_json_response(
                        data={'error': _('Invalid value for %s! Must be a number.') % field}, status=400
                    )

            # Create the design record
            design = self.env['design'].sudo().create(design_vals)

            # Use SQL query to force-save `street_address`
            street_address = params.get('street_address', '').replace("'",
                                                                      "''")  # Escape single quotes to prevent SQL errors
            if street_address:
                query = f"""
                        UPDATE design 
                        SET street_address = '{street_address}' 
                        WHERE id = {design.id}
                    """
                self.env.cr.execute(query)

            # Associate the design with the calendar event
            event.sudo().write({'design_ids': [(4, design.id)]})

            return request.make_json_response(
                data={
                    'message': _('Design created and associated successfully!'),
                    'design_id': design.id
                },
                status=200
            )
        except Exception as e:
            return request.make_json_response(
                data={'error': _('An unexpected error occurred: %s') % str(e)}, status=500
            )

    @api.model
    def get_designs(self, params, headers):
        """Retrieve relevant designs for a given calendar event"""
        try:
            # Validate required parameters
            required_params = ['client_key', 'client_secret', 'calendar_event_id']
            for param in required_params:
                if not params.get(param):
                    return request.make_json_response(
                        data={'error': _('%s is required!') % param}, status=400
                    )

            # Validate client authentication
            if not self.validate_auth(params):
                return request.make_json_response(
                    data={'error': _('Authentication failed!')}, status=401
                )

            # Get the calendar event by ID
            try:
                event_id = int(params.get('calendar_event_id'))
            except ValueError:
                return request.make_json_response(
                    data={'error': _('Invalid calendar_event_id value!')}, status=400
                )

            event = self.env['calendar.event'].sudo().browse(event_id)
            if not event or not event.exists():
                return request.make_json_response(
                    data={'error': _('Calendar event not found!')}, status=404
                )

            # Retrieve related designs
            designs = self.env['design'].sudo().search([('id', 'in', event.design_ids.ids)])
            result = []
            base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url')

            for design in designs:
                usage_url = False

                # Get the file URL if the usage field is available
                if design.usage:
                    attachment = self.env['ir.attachment'].sudo().search([
                        ('res_model', '=', 'design'),
                        ('res_id', '=', design.id),
                        ('res_field', '=', 'usage')
                    ], limit=1)

                    if attachment:
                        attachment.sudo().write({'public': True})
                        usage_url = f"{base_url}/web/content/{attachment.id}?download=true"

                result.append({
                    'design_id': design.id,
                    'design_name': design.design_name or "",
                    'first_name': design.first_name or "",
                    'last_name': design.last_name or "",
                    'phone_number': design.phone_number or "",
                    'email': design.email or "",
                    'city': design.city or "",
                    'state': design.state or "",
                    'zip_code': design.zip_code or "",
                    'utility_provider': design.utility_provider or "",
                    'proposal_eta': design.proposal_eta or "",
                    'discounts': design.discounts or "",
                    'proposal_notes': design.proposal_notes or "",
                    'average_bill': design.average_bill or "",
                    'usage_url': usage_url or "",
                    'rate_type': design.rate_type or "",
                    'design_links': [
                        {
                            'id': link.id,
                            'name': link.name,
                            'link': link.link,
                        } for link in design.design_link_ids
                    ]
                })

            return request.make_json_response(
                data={'designs': result}, status=200
            )
        except Exception as e:
            return request.make_json_response(
                data={'error': _('An unexpected error occurred: %s') % str(e)}, status=500
            )

    @api.model
    def create_project(self, params, headers):
        """Create a new project and associate it with a calendar event"""
        try:
            # Validate required parameters
            required_params = ['client_key', 'client_secret', 'calendar_event_id', 'customer_name', 'name']
            for param in required_params:
                if not params.get(param):
                    return request.make_json_response(
                        data={'error': _('%s is required!') % param}, status=400
                    )

            # Validate client authentication
            if not self.validate_auth(params):
                return request.make_json_response(
                    data={'error': _('Authentication failed!')}, status=401
                )

            # Get the calendar event by ID
            try:
                event_id = int(params.get('calendar_event_id'))
            except ValueError:
                return request.make_json_response(
                    data={'error': _('Invalid calendar_event_id value!')}, status=400
                )

            event = self.env['calendar.event'].sudo().browse(event_id)
            if not event or not event.exists():
                return request.make_json_response(
                    data={'error': _('Calendar event not found!')}, status=404
                )

            # Explicitly check for required 'name' (project name)
            if not params.get('name'):
                return request.make_json_response(
                    data={'error': _('Project name (name) is required!')}, status=400
                )

            # Prepare values for project creation
            project_vals = {
                field: params.get(field, False) for field in [
                    'customer_name', 'name', 'phone', 'email', 'city', 'state', 'zip_code',
                    'reroof', 'mount', 'hoa', 'gated_access', 'battery',
                    'utility_bill_holder', 'provider', 'finance_type', 'installer',
                    'lead_origin', 'requested_site_survey_date', 'custom_ss_times',
                    'notes', 'special_request'
                ]
            }

            # Convert system_size to float
            try:
                project_vals['system_size'] = float(params.get('system_size')) if params.get('system_size') else 0.0
            except ValueError:
                return request.make_json_response(
                    data={'error': _('Invalid value for system_size! Must be a number.')}, status=400
                )

            # Handle file uploads
            if 'usage_files' in request.httprequest.files:
                uploaded_file = request.httprequest.files['usage_files']
                project_vals['usage_files'] = [(0, 0, {
                    'name': uploaded_file.filename,
                    'datas': base64.b64encode(uploaded_file.read()).decode('utf-8'),
                })] if uploaded_file else False

            if 'additional_files' in request.httprequest.files:
                uploaded_file = request.httprequest.files['additional_files']
                project_vals['additional_files'] = [(0, 0, {
                    'name': uploaded_file.filename,
                    'datas': base64.b64encode(uploaded_file.read()).decode('utf-8'),
                })] if uploaded_file else False

            # Create the project record
            project = self.env['project.project'].sudo().create(project_vals)

            # Use SQL query to force-save `street_address`
            street_address = params.get('street_address', '').replace("'", "''")  # Escape single quotes
            if street_address:
                query = f"""
                            UPDATE project_project
                            SET street_address = '{street_address}'
                            WHERE id = {project.id}
                        """
                self.env.cr.execute(query)

            # Associate the project with the calendar event
            event.sudo().write({'project_ids': [(4, project.id)]})

            return request.make_json_response(
                data={
                    'message': _('Project created and associated successfully!'),
                    'project_id': project.id
                },
                status=200
            )
        except Exception as e:
            return request.make_json_response(
                data={'error': _('An unexpected error occurred: %s') % str(e)}, status=500
            )

    @api.model
    def add_design_link(self, params, headers):
        """API endpoint to add a design link to an existing design."""
        try:
            # Required parameters
            required_params = ['client_key', 'client_secret', 'design_id', 'design_link','name']
            for param in required_params:
                if not params.get(param):
                    return request.make_json_response(
                        data={'error': _('%s is required!') % param}, status=400
                    )

            # Validate authentication
            if not self.validate_auth(params):
                return request.make_json_response(
                    data={'error': _('Authentication failed!')}, status=401
                )

            # Get design record
            try:
                design_id = int(params.get('design_id'))
                design = self.env['design'].sudo().browse(design_id)
                if not design.exists():
                    return request.make_json_response(
                        data={'error': _('Design not found!')}, status=404
                    )
            except ValueError:
                return request.make_json_response(
                    data={'error': _('Invalid design_id!')}, status=400
                )

            # Create new Design Link record
            new_link = self.env['design.link'].sudo().create({
                'design_id': design.id,
                'name': params.get('name'),
                'link': params.get('design_link')
            })

            return request.make_json_response(
                data={'message': _('Design link added successfully!'), 'design_link_id': new_link.id},
                status=200
            )
        except Exception as e:
            _logger.error("Error in add_design_link: %s", str(e))
            return request.make_json_response(
                data={'error': _('An unexpected error occurred: %s') % str(e)}, status=500
            )

    @api.model
    def choose_sold_design(self, params, headers):
        """Assign a sold design link to a calendar event"""
        try:
            # Validate required parameters
            required_params = ['client_key', 'client_secret', 'calendar_event_id', 'design_link_id']
            for param in required_params:
                if not params.get(param):
                    return request.make_json_response(
                        data={'error': _('%s is required!') % param}, status=400
                    )

            # Validate client authentication
            if not self.validate_auth(params):
                return request.make_json_response(
                    data={'error': _('Authentication failed!')}, status=401
                )

            # Get the Calendar Event
            try:
                event_id = int(params.get('calendar_event_id'))
            except ValueError:
                return request.make_json_response(
                    data={'error': _('Invalid calendar_event_id value!')}, status=400
                )

            event = self.env['calendar.event'].sudo().browse(event_id)
            if not event or not event.exists():
                return request.make_json_response(
                    data={'error': _('Calendar event not found!')}, status=404
                )

            # Get the Design
            try:
                design_id = int(params.get('design_link_id'))
            except ValueError:
                return request.make_json_response(
                    data={'error': _('Invalid design_id value!')}, status=400
                )

            design = self.env['design.link'].sudo().browse(design_id)
            if not design or not design.exists():
                return request.make_json_response(
                    data={'error': _('Design link not found!')}, status=404
                )

            # Associate the design with the calendar event
            event.sudo().write({'sold_design_link_id': design.id})


            return request.make_json_response(
                data={
                    'message': _('Sold Design linked successfully!'),
                    'event_id': event.id,
                    'design_link_id': design.id
                },
                status=200
            )
        except Exception as e:
            return request.make_json_response(
                data={'error': _('An unexpected error occurred: %s') % str(e)}, status=500
            )

    @api.model
    def create_sale_order_quotation(self, params, headers):
        """Create a new Sales Order Quotation in Odoo"""
        
        _logger.info("create_sale_order_quotation called with params keys: %s", list(params.keys()))
        _logger.info("company_id in params: %s (type: %s)", params.get('company_id'), type(params.get('company_id')))
        
        # Validate required parameters
        required_params = ['client_key', 'client_secret', 'client_name', 'material', 'quantity']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        try:
            # Get company_id from params or use default (do this first)
            company_id = params.get('company_id')
            _logger.info("Creating sale order with company_id from params: %s", company_id)
            
            if company_id:
                try:
                    company = self.env['res.company'].sudo().browse(int(company_id))
                    if not company.exists():
                        _logger.warning("Invalid company_id %s provided, using default company", company_id)
                        company = self.env.company
                    else:
                        _logger.info("Using provided company: %s (ID: %s)", company.name, company.id)
                except (ValueError, TypeError) as e:
                    _logger.warning("Error parsing company_id %s: %s, using default company", company_id, str(e))
                    company = self.env.company
            else:
                # Use default company if not provided
                _logger.info("No company_id provided, using default company: %s (ID: %s)", self.env.company.name, self.env.company.id)
                company = self.env.company
            
            # Find or create client partner
            client_name = params.get('client_name')
            client_id_param = params.get('client_id')
            
            if client_id_param:
                # Use existing client ID if provided
                client = self.env['res.partner'].sudo().browse(client_id_param)
                if not client.exists():
                    return request.make_json_response(
                        data={'error': 'Invalid client_id'}, status=400
                    )
            else:
                # Search for existing client by name
                client = self.env['res.partner'].sudo().search([
                    ('name', '=', client_name),
                    ('is_company', '=', True)
                ], limit=1)
                
                if not client:
                    # Create new client with company association
                    create_vals = {
                        'name': client_name,
                        'is_company': True,
                        'customer_rank': 1,
                    }
                    # Add company to many-to-many if field exists
                    if 'related_company_ids' in self.env['res.partner']._fields:
                        create_vals['related_company_ids'] = [(4, company.id)]
                    client = self.env['res.partner'].sudo().create(create_vals)
                    _logger.info("Created new client %s and associated with company %s", client_name, company.name)

            # Ensure client is associated with the target company via many-to-many field
            # Check if related_company_ids field exists (from partner_extension module)
            if hasattr(client, 'related_company_ids'):
                try:
                    if company.id not in client.related_company_ids.ids:
                        _logger.info("Adding company %s to client %s related companies", company.name, client.name)
                        client.sudo().write({
                            'related_company_ids': [(4, company.id)]  # Add company to many-to-many
                        })
                except Exception as e:
                    _logger.warning("Could not access related_company_ids field: %s", str(e))
            else:
                _logger.debug("related_company_ids field not available on partner model")
            
            # Ensure client's company_id is compatible (either False for shared or matches target company)
            if client.company_id and client.company_id.id != company.id:
                _logger.info("Client %s belongs to company %s, making it shared for compatibility", 
                           client.name, client.company_id.name)
                client.sudo().write({'company_id': False})  # Make it shared across companies

            # Get material from params and map to material_type
            material = params.get('material')
            
            # Map material name to material_type value
            material_type_mapping = {
                'BUTYL RECLAIM RUBBER GR 40': 'butyl_reclaim_rubber_gr_40',
                'Copper Wire': 'copper_wire',
            }
            
            material_type = material_type_mapping.get(material)
            if not material_type:
                return request.make_json_response(
                    data={'error': f'Invalid material "{material}". Supported materials: {", ".join(material_type_mapping.keys())}'}, 
                    status=400
                )
            
            # Search for product by material_type
            product = self.env['product.product'].sudo().search([
                ('product_tmpl_id.material_type', '=', material_type),
                ('sale_ok', '=', True)
            ], limit=1)
            
            if not product:
                return request.make_json_response(
                    data={'error': f'Product with material type "{material}" not found in Odoo. Please create a product with this material type first.'}, 
                    status=404
                )

            # Get quantity
            quantity = float(params.get('quantity'))

            # Create Sales Order Quotation with all RFQ costing fields
            sale_order_vals = {
                'partner_id': client.id,
                'company_id': company.id,
                'state': 'awaiting_costs_and_shipping',  # Start in Awaiting Costs & Shipping stage
            }
            
            # Add RFQ reference if provided
            if params.get('rfq_reference'):
                sale_order_vals['rfq_reference'] = params.get('rfq_reference')
            
            # Add destination port if provided
            if params.get('destination_port'):
                sale_order_vals['destination_port'] = params.get('destination_port')
            
            # Add cost components if provided
            if params.get('rm_cost_sr_per_mt'):
                sale_order_vals['rm_cost_sr_per_mt'] = float(params.get('rm_cost_sr_per_mt'))
            
            if params.get('manpower_cost_sr_per_mt'):
                sale_order_vals['manpower_cost_sr_per_mt'] = float(params.get('manpower_cost_sr_per_mt'))
            
            if params.get('electricity_cost_sr_per_mt'):
                sale_order_vals['electricity_cost_sr_per_mt'] = float(params.get('electricity_cost_sr_per_mt'))
            
            if params.get('management_cost_sr_per_mt'):
                sale_order_vals['management_cost_sr_per_mt'] = float(params.get('management_cost_sr_per_mt'))
            
            # Add container and freight if provided
            if params.get('container_capacity_mt'):
                sale_order_vals['container_capacity_mt'] = float(params.get('container_capacity_mt'))
            
            if params.get('freight_cost_usd_per_container'):
                sale_order_vals['freight_cost_usd_per_container'] = float(params.get('freight_cost_usd_per_container'))
            
            # Add costing results if provided
            if params.get('total_cost_fob_usd'):
                sale_order_vals['total_cost_fob_usd'] = float(params.get('total_cost_fob_usd'))
            
            if params.get('target_margin_percentage'):
                sale_order_vals['target_margin_percentage'] = float(params.get('target_margin_percentage'))
            
            if params.get('actual_margin_percentage'):
                sale_order_vals['actual_margin_percentage'] = float(params.get('actual_margin_percentage'))
            
            if params.get('final_selling_price'):
                sale_order_vals['final_selling_price'] = float(params.get('final_selling_price'))
            
            _logger.info("Creating sale order with company_id: %s (%s)", company.id, company.name)

            sale_order = self.env['sale.order'].sudo().create(sale_order_vals)
            
            # Explicitly set state again to ensure it's locked in and not reset by any Odoo defaults/overrides
            sale_order.sudo().write({'state': 'awaiting_costs_and_shipping'})

            # Create Sales Order Line
            sale_order_line_vals = {
                'order_id': sale_order.id,
                'product_id': product.id,
                'product_uom_qty': quantity,
                'name': product.name,  # Use product name
            }
            
            # Set price if provided
            if params.get('price_unit'):
                sale_order_line_vals['price_unit'] = float(params.get('price_unit'))

            self.env['sale.order.line'].sudo().create(sale_order_line_vals)

            # Read the final state after all operations
            final_state = sale_order.state
            _logger.info("Sale order %s creation completed. Final state: %s", sale_order.name, final_state)

            # Success response
            success_message = f'Sales Order {sale_order.name} created successfully'
            return request.make_json_response(
                data={
                    'message': success_message,
                    'sale_order_id': sale_order.id,
                    'sale_order_name': sale_order.name,
                    'client_id': sale_order.partner_id.id,
                    'client_name': sale_order.partner_id.name,
                    'state': final_state,
                    'material': material,
                    'quantity': quantity,
                },
                status=200
            )

        except Exception as e:
            _logger.error("Error creating Sales Order Quotation: %s", str(e))
            return request.make_json_response(
                data={'error': f'Failed to create Sales Order Quotation: {str(e)}'}, status=500
            )

    @api.model
    def get_user_companies(self, params, headers):
        """Get related companies for a user by user_id"""
        
        # Validate required parameters
        required_params = ['client_key', 'client_secret', 'user_id']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        try:
            user_id = int(params.get('user_id'))
            user = self.sudo().search([('id', '=', user_id)], limit=1)
            
            if not user:
                return request.make_json_response(
                    data={'error': 'User not found!'}, status=404
                )
            
            # Get related companies
            companies = []
            for company in user.related_company_ids:
                companies.append({
                    'id': company.id,
                    'name': company.name,
                })
            
            return request.make_json_response(
                data={
                    'user_id': user.id,
                    'user_name': user.name,
                    'companies': companies,
                    'total': len(companies)
                },
                status=200
            )

        except Exception as e:
            _logger.error("Error getting user companies: %s", str(e))
            return request.make_json_response(
                data={'error': f'Failed to get user companies: {str(e)}'}, status=500
            )

    @api.model
    def get_clients(self, params, headers):
        """Get list of clients (partners) from Odoo"""
        
        # Validate required parameters
        required_params = ['client_key', 'client_secret']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        try:
            # Build search domain for customers
            domain = [
                ('is_company', '=', True),
                ('customer_rank', '>', 0),  # Only customers
            ]
            
            # Add search term if provided
            search_term = params.get('search', '').strip()
            if search_term:
                domain.append(('name', 'ilike', search_term))

            # Search for partners
            partners = self.env['res.partner'].sudo().search(domain, order='name asc', limit=100)

            # Build client list
            clients = []
            for partner in partners:
                clients.append({
                    'id': partner.id,
                    'name': partner.name,
                    'email': partner.email or '',
                    'phone': partner.phone or '',
                    'street': partner.street or '',
                    'city': partner.city or '',
                    'country': partner.country_id.name if partner.country_id else '',
                })

            # Success response
            return request.make_json_response(
                data={
                    'clients': clients,
                    'total': len(clients)
                },
                status=200
            )

        except Exception as e:
            _logger.error("Error getting clients: %s", str(e))
            return request.make_json_response(
                data={'error': f'Failed to get clients: {str(e)}'}, status=500
            )

    @api.model
    def get_sale_order_quotations(self, params, headers):
        """Get list of sales order quotations from Odoo"""
        
        # Validate required parameters
        required_params = ['client_key', 'client_secret']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        try:
            # Build search domain
            domain = []
            
            # Filter by state if provided (draft = quotations, sale = confirmed orders, awaiting_costs_and_shipping = pending costing, pending_shipping_cost = waiting for freight)
            state_filter = params.get('state', 'draft')
            if state_filter == 'draft':
                domain.append(('state', '=', 'draft'))  # Only quotations
            elif state_filter == 'sale':
                domain.append(('state', '=', 'sale'))  # Only confirmed orders
            elif state_filter == 'awaiting_costs_and_shipping':
                domain.append(('state', '=', 'awaiting_costs_and_shipping'))  # Pending costing
            elif state_filter == 'pending_shipping_cost':
                domain.append(('state', '=', 'pending_shipping_cost'))  # Waiting for freight costs
            # If 'all' or not specified, get all states
            
            # Search for sale orders
            sale_orders = self.env['sale.order'].sudo().search(domain, order='date_order desc, id desc', limit=100)

            # Build quotations list
            quotations = []
            for order in sale_orders:
                # Get order lines info
                order_lines = []
                for line in order.order_line:
                    order_lines.append({
                        'product_id': line.product_id.id,
                        'product_name': line.product_id.name,
                        'quantity': line.product_uom_qty,
                        'unit_price': line.price_unit,
                        'subtotal': line.price_subtotal,
                    })
                
                quotations.append({
                    'id': order.id,
                    'name': order.name,
                    'netaj_reference': order.netaj_reference if hasattr(order, 'netaj_reference') else '',
                    'client_id': order.partner_id.id,
                    'client_name': order.partner_id.name,
                    'client_email': order.partner_id.email or '',
                    'client_phone': order.partner_id.phone or '',
                    'state': order.state,
                    'date_order': order.date_order.isoformat() if order.date_order else '',
                    'amount_untaxed': order.amount_untaxed,
                    'amount_tax': order.amount_tax,
                    'amount_total': order.amount_total,
                    'currency': order.currency_id.name if order.currency_id else '',
                    'destination_port': order.destination_port if hasattr(order, 'destination_port') else '',
                    'order_lines': order_lines,
                    'order_line_count': len(order_lines),
                })

            # Success response
            return request.make_json_response(
                data={
                    'quotations': quotations,
                    'total': len(quotations)
                },
                status=200
            )

        except Exception as e:
            _logger.error("Error getting sale order quotations: %s", str(e))
            return request.make_json_response(
                data={'error': f'Failed to get sale order quotations: {str(e)}'}, status=500
            )

    @api.model
    def get_suppliers(self, params, headers):
        """Get list of suppliers/vendors from Odoo"""
        
        # Validate required parameters
        required_params = ['client_key', 'client_secret']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        try:
            # Build search domain for suppliers/vendors
            # Filter by supplier_rank > 0 to get actual vendors/suppliers
            domain = [
                ('is_company', '=', True),
                ('supplier_rank', '>', 0),  # Filter by supplier_rank to get vendors
            ]
            
            # Add search term if provided
            search_term = params.get('search', '').strip()
            if search_term:
                domain.append(('name', 'ilike', search_term))
            
            # Filter by category if provided (for shipping companies, etc.)
            category = params.get('category', '').strip()
            if category:
                # Search for partners with specific category
                category_partners = self.env['res.partner.category'].sudo().search([
                    ('name', 'ilike', category)
                ], limit=1)
                if category_partners:
                    domain.append(('category_id', 'in', category_partners.ids))

            # Search for partners
            partners = self.env['res.partner'].sudo().search(domain, order='name asc', limit=100)

            # Build supplier list
            suppliers = []
            for partner in partners:
                suppliers.append({
                    'id': partner.id,
                    'name': partner.name,
                    'email': partner.email or '',
                    'phone': partner.phone or '',
                    'street': partner.street or '',
                    'city': partner.city or '',
                    'country': partner.country_id.name if partner.country_id else '',
                    'supplier_rank': partner.supplier_rank,
                })

            # Success response
            return request.make_json_response(
                data={
                    'suppliers': suppliers,
                    'total': len(suppliers)
                },
                status=200
            )

        except Exception as e:
            _logger.error("Error getting suppliers: %s", str(e))
            return request.make_json_response(
                data={'error': f'Failed to get suppliers: {str(e)}'}, status=500
            )

    @api.model
    def get_pending_costing_rfqs(self, params, headers):
        """Get list of RFQs pending costing from Odoo"""
        
        # Validate required parameters
        required_params = ['client_key', 'client_secret']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        try:
            # Search for sale orders that are in RFQ stages and need costing
            # Match frontend \"Pending Costs\" logic: RFQs that are new or awaiting costs
            # and with costing_status pending / in progress / not set.
            domain = [
                ('state', 'in', ['new', 'awaiting_costs_and_shipping']),
                ('costing_status', 'in', ['pending', 'in_progress', False]),
            ]
            
            # Optional: filter by date range
            date_from = params.get('date_from')
            date_to = params.get('date_to')
            if date_from:
                domain.append(('date_order', '>=', date_from))
            if date_to:
                domain.append(('date_order', '<=', date_to))
            
            sale_orders = self.env['sale.order'].sudo().search(domain, order='date_order desc, id desc', limit=100)

            # Build RFQs list
            rfqs = []
            for order in sale_orders:
                # Get order lines info
                order_lines = []
                for line in order.order_line:
                    order_lines.append({
                        'product_id': line.product_id.id,
                        'product_name': line.product_id.name,
                        'quantity': line.product_uom_qty,
                        'unit_price': line.price_unit,
                        'price_subtotal': line.price_subtotal,
                    })
                
                rfqs.append({
                    'id': order.id,
                    'name': order.name,
                    'client_id': order.partner_id.id,
                    'client_name': order.partner_id.name,
                    'client_email': order.partner_id.email or '',
                    'client_phone': order.partner_id.phone or '',
                    'state': order.state,
                    'costing_status': order.costing_status or 'pending',
                    'date_order': order.date_order.isoformat() if order.date_order else None,
                    'amount_total': order.amount_total,
                    'order_lines': order_lines,
                    'order_line_count': len(order_lines),
                    'netaj_reference': order.netaj_reference or '',
                })

            # Success response
            return request.make_json_response(
                data={
                    'rfqs': rfqs,
                    'total': len(rfqs)
                },
                status=200
            )

        except Exception as e:
            _logger.error("Error getting pending costing RFQs: %s", str(e))
            return request.make_json_response(
                data={'error': f'Failed to get pending costing RFQs: {str(e)}'}, status=500
            )

    @api.model
    def get_costing_history(self, params, headers):
        """Get list of costing history from Odoo netaj.costing model"""
        
        # Validate required parameters
        required_params = ['client_key', 'client_secret']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        try:
            # Check if netaj.costing model exists
            if 'netaj.costing' not in self.env.registry:
                return request.make_json_response(
                    data={'error': 'Costing module not installed'}, status=404
                )

            # Build search domain
            domain = []
            
            # Filter by status if provided
            status_filter = params.get('status', '').strip()
            if status_filter and status_filter.lower() != 'all':
                domain.append(('costing_status', '=', status_filter))
            else:
                # Default: show approved, submitted, and completed costings
                domain.append(('costing_status', 'in', ['approved', 'submitted', 'completed']))
            
            # Search for costing records
            costings = self.env['netaj.costing'].sudo().search(domain, order='create_date desc', limit=100)

            # Build costing history list
            costing_list = []
            for costing in costings:
                # Parse costing data snapshot if available
                cost_snapshot = {}
                if costing.costing_data:
                    try:
                        import json
                        cost_snapshot = json.loads(costing.costing_data)
                    except (json.JSONDecodeError, TypeError):
                        cost_snapshot = {}
                
                costing_list.append({
                    'id': costing.id,
                    'costing_reference': costing.name,
                    'sales_rfq_id': costing.sale_order_id.name if costing.sale_order_id else '',
                    'rfq_reference': costing.sale_order_id.netaj_reference if costing.sale_order_id and hasattr(costing.sale_order_id, 'netaj_reference') else '',
                    'client_id': costing.client_id.id if costing.client_id else None,
                    'client_name': costing.client_id.name if costing.client_id else '',
                    'client_code': '',
                    'production_volume_mt': costing.production_volume_mt or 0,
                    'destination_port': costing.destination_port or '',
                    'container_capacity_mt': costing.container_capacity_mt or 0,
                    'final_selling_price': costing.final_selling_price or 0,
                    'total_cost_fob_usd': costing.total_cost_fob_usd or 0,
                    'shipping_cost_usd_per_container': costing.freight_cost_usd_per_container or 0,
                    'actual_margin_percentage': costing.actual_margin_percentage or 0,
                    'workflow_status': costing.costing_status or 'pending',
                    'cost_snapshot': cost_snapshot,
                    'admin_approved_at': costing.costs_submitted_at.isoformat() if costing.costs_submitted_at else None,
                    'costs_submitted_at': costing.costs_submitted_at.isoformat() if costing.costs_submitted_at else None,
                    'created_at': costing.create_date.isoformat() if costing.create_date else None,
                })

            # Success response
            return request.make_json_response(
                data={
                    'costings': costing_list,
                    'total': len(costing_list)
                },
                status=200
            )

        except Exception as e:
            _logger.error("Error getting costing history: %s", str(e))
            return request.make_json_response(
                data={'error': f'Failed to get costing history: {str(e)}'}, status=500
            )

    @api.model
    def submit_costing_calculation(self, params, headers):
        """Submit costing calculation and update sale order"""
        
        # Validate required parameters
        required_params = ['client_key', 'client_secret', 'sale_order_id']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        try:
            sale_order_id = params.get('sale_order_id')
            # Try to get costing_data from request body first, then from params
            costing_data = None
            if hasattr(request, 'jsonrequest') and request.jsonrequest:
                costing_data = request.jsonrequest.get('costing_data')
            if not costing_data:
                # Try from params (for query string or form data)
                costing_data = params.get('costing_data')
                # If it's a string, try to parse it as JSON
                if isinstance(costing_data, str):
                    import json
                    try:
                        costing_data = json.loads(costing_data)
                    except json.JSONDecodeError:
                        pass
            
            if not costing_data:
                return request.make_json_response(
                    data={'error': 'costing_data is required!'}, status=400
                )
            
            # Get sale order
            sale_order = self.env['sale.order'].sudo().browse(sale_order_id)
            if not sale_order.exists():
                return request.make_json_response(
                    data={'error': 'Sale order not found'}, status=404
                )
            
            # Extract costing data
            rm_cost = costing_data.get('rm_cost_sr_per_mt', 0)
            manpower_cost = costing_data.get('manpower_cost_sr_per_mt', 0)
            electricity_cost = costing_data.get('electricity_cost_sr_per_mt', 0)
            management_cost = costing_data.get('management_cost_sr_per_mt', 0)
            container_capacity = costing_data.get('container_capacity_mt', 20)
            freight_cost = costing_data.get('freight_cost_usd_per_container', 0)
            target_margin = costing_data.get('target_margin_percentage', 15)
            total_cost_fob = costing_data.get('total_cost_fob_usd', 0)
            selling_price_cfr = costing_data.get('selling_price_cfr_usd', 0)
            final_selling_price = costing_data.get('final_selling_price', 0)
            actual_margin = costing_data.get('actual_margin_percentage', 0)
            competitor_benchmark = costing_data.get('competitor_benchmark_price')
            cost_snapshot = costing_data.get('cost_snapshot', {})
            
            # Update sale order with costing data
            update_vals = {
                'costing_status': 'submitted',
                'rm_cost_sr_per_mt': rm_cost,
                'manpower_cost_sr_per_mt': manpower_cost,
                'electricity_cost_sr_per_mt': electricity_cost,
                'management_cost_sr_per_mt': management_cost,
                'container_capacity_mt': container_capacity,
                'freight_cost_usd_per_container': freight_cost,
                'target_margin_percentage': target_margin,
                'total_cost_fob_usd': total_cost_fob,
                'selling_price_cfr_usd': selling_price_cfr,
                'final_selling_price': final_selling_price,
                'actual_margin_percentage': actual_margin,
                'costs_submitted_at': fields.Datetime.now(),
                'costs_submitted_by': self.env.user.id,
            }
            
            if competitor_benchmark:
                update_vals['competitor_benchmark_price'] = competitor_benchmark
            
            # Store costing snapshot as JSON
            if cost_snapshot:
                import json
                update_vals['costing_data'] = json.dumps(cost_snapshot)
            
            sale_order.write(update_vals)
            
            # Update sale order line prices if final_selling_price is set
            if final_selling_price > 0 and sale_order.order_line:
                for line in sale_order.order_line:
                    line.write({'price_unit': final_selling_price})
            
            # Update sale order state to awaiting shipping cost
            if sale_order.state == 'new' or sale_order.state == 'awaiting_costs_and_shipping':
                sale_order.write({'state': 'awaiting_costs_and_shipping'})
            
            # Success response
            return request.make_json_response(
                data={
                    'message': 'Costing calculation submitted successfully!',
                    'sale_order_id': sale_order.id,
                    'sale_order_name': sale_order.name,
                    'final_selling_price': final_selling_price,
                    'state': sale_order.state,
                },
                status=200
            )

        except Exception as e:
            _logger.error("Error submitting costing calculation: %s", str(e))
            return request.make_json_response(
                data={'error': f'Failed to submit costing calculation: {str(e)}'}, status=500
            )

    @api.model
    def update_sale_order_price(self, params, headers):
        """Update sale order line prices"""
        
        # Validate required parameters
        required_params = ['client_key', 'client_secret', 'sale_order_id', 'price_unit']
        for param in required_params:
            if not params.get(param):
                return request.make_json_response(
                    data={'error': f'{param} is required!'}, status=400
                )

        # Validate client key and secret
        if not self.validate_auth(params):
            return request.make_json_response(
                data={'error': 'Authentication failed!'}, status=401
            )

        try:
            sale_order_id = params.get('sale_order_id')
            price_unit = float(params.get('price_unit'))
            
            # Get sale order
            sale_order = self.env['sale.order'].sudo().browse(sale_order_id)
            if not sale_order.exists():
                return request.make_json_response(
                    data={'error': 'Sale order not found'}, status=404
                )
            
            # Update all order line prices
            if sale_order.order_line:
                for line in sale_order.order_line:
                    line.write({'price_unit': price_unit})
            
            # Success response
            return request.make_json_response(
                data={
                    'message': 'Sale order prices updated successfully!',
                    'sale_order_id': sale_order.id,
                    'sale_order_name': sale_order.name,
                    'price_unit': price_unit,
                },
                status=200
            )

        except Exception as e:
            _logger.error("Error updating sale order price: %s", str(e))
            return request.make_json_response(
                data={'error': f'Failed to update sale order price: {str(e)}'}, status=500
            )

    @api.model
    def confirm_sale_order_quotation(self, params, headers):
        """Transition a sale order from 'quoting' to 'sale' state."""
        _logger.info("confirm_sale_order_quotation called with params: %s", params)
        auth_status = self.validate_auth(params)
        if not auth_status:
            _logger.warning("Authentication failed in confirm_sale_order_quotation")
            return {'error': 'Authentication failed!'}

        sale_order_id = params.get('sale_order_id')
        if not sale_order_id:
            _logger.error("Missing sale_order_id in confirm_sale_order_quotation")
            return {'error': 'Missing sale_order_id'}

        try:
            sale_order = self.env['sale.order'].sudo().browse(int(sale_order_id))
            if not sale_order.exists():
                return {'error': 'Sale order not found'}

            # Explicitly set state to 'sale' (Client Confirmed)
            _logger.info("Confirming sale order %s (ID: %s)", sale_order.name, sale_order.id)
            sale_order.sudo().write({'state': 'sale'})

            return {
                'message': 'Sale order confirmed successfully!',
                'sale_order_id': sale_order.id,
                'state': 'sale',
            }

        except Exception as e:
            _logger.error("Error confirming sale order: %s", str(e))
            return {'error': f'Failed to confirm sale order: {str(e)}'}

    @api.model
    def create_invoice_for_sale_order(self, params, headers):
        """Create a draft invoice for a confirmed sale order."""
        _logger.info("create_invoice_for_sale_order called with params: %s", params)
        auth_status = self.validate_auth(params)
        if not auth_status:
            _logger.warning("Authentication failed in create_invoice_for_sale_order")
            return {'error': 'Authentication failed!'}

        sale_order_id = params.get('sale_order_id')
        if not sale_order_id:
            _logger.error("Missing sale_order_id in create_invoice_for_sale_order")
            return {'error': 'Missing sale_order_id'}

        try:
            sale_order = self.env['sale.order'].sudo().browse(int(sale_order_id))
            if not sale_order.exists():
                return {'error': 'Sale order not found'}

            if sale_order.state != 'sale':
                return {'error': f'Order {sale_order.name} is not in confirmed state (current state: {sale_order.state})'}

            # Create invoice
            _logger.info("Creating invoice for sale order %s (ID: %s)", sale_order.name, sale_order.id)
            invoice = sale_order.sudo()._create_invoices()
            
            if not invoice:
                return {'error': 'Failed to create invoice. Check if products are invoiceable or if invoice already exists.'}

            return {
                'message': 'Invoice created successfully!',
                'invoice_id': invoice.id,
                'invoice_name': invoice.name or 'Draft Invoice',
                'state': invoice.state,
            }

        except Exception as e:
            _logger.error("Error creating invoice: %s", str(e))
            return {'error': f'Failed to create invoice: {str(e)}'}
