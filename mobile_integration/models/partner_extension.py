# -*- coding: utf-8 -*-

from odoo import models, fields, api


class ResPartner(models.Model):
    _inherit = 'res.partner'

    related_company_ids = fields.Many2many(
        'res.company',
        'partner_company_rel',
        'partner_id',
        'company_id',
        string="Related Companies",
        help="Companies that this partner is associated with. If set, the partner can be used in sale orders for these companies."
    )

