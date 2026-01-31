# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request, Response
import json

class CustomAPI(http.Controller):
    @http.route('/api/v2/custom/post/user/login', type='http', auth='none', methods=['GET', 'POST'], csrf=False)
    def login(self, **kw):
        if request.httprequest.method == 'GET':
            email = kw.get('email')
            password = kw.get('password')
            mobile_token = kw.get('mobile_token')
            client_key = kw.get('client_key')
            client_secret = kw.get('client_secret')

            # Dummy login validation
            if email == 'sameerz09@hotmail.com' and password == '00972597089689':
                response_data = {
                    'full_name': 'Sameer',
                    'mobile': '00972597089689',
                    'user_id': 1
                }
                return Response(json.dumps(response_data), content_type='application/json', status=200)
            else:
                response_data = {'error': 'Invalid email or password'}
                return Response(json.dumps(response_data), content_type='application/json', status=401)

        elif request.httprequest.method == 'POST':
            data = request.jsonrequest
            email = data.get('email')
            password = data.get('password')
            mobile_token = data.get('mobile_token')
            client_key = data.get('client_key')
            client_secret = data.get('client_secret')

            # Dummy login validation
            if email == 'sameerz09@hotmail.com' and password == '00972597089689':
                response_data = {
                    'full_name': 'Sameer',
                    'mobile': '00972597089689',
                    'user_id': 1
                }
                return Response(json.dumps(response_data), content_type='application/json', status=200)
            else:
                response_data = {'error': 'Invalid email or password'}
                return Response(json.dumps(response_data), content_type='application/json', status=401)


