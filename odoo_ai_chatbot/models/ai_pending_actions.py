import json
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


TTL = timedelta(minutes=10)
ACTIONS = [
    ('create', 'Create'), ('activity', 'Schedule activity'), ('update', 'Update'),
    ('delete', 'Delete'), ('translate', 'Translate'), ('method', 'Run action'),
]
METHODS = {
    'action_confirm', 'action_cancel', 'action_draft', 'action_done', 'action_approve',
    'action_archive', 'action_unarchive', 'toggle_active', 'action_post',
    'button_confirm', 'button_cancel', 'button_draft', 'button_validate',
    'button_done', 'button_approve',
}
BLOCKED = {
    'res.users', 'res.groups', 'res.company', 'res.currency', 'mail.template',
    'account.journal', 'account.payment.method', 'account.fiscal.position',
    'payment.token', 'payment.provider', 'mail.activity',
}


def allowed_model(env, name):
    if not name or name in BLOCKED or name.startswith(('ir.', 'ai.', 'res.users.', 'res.config.', 'base.')):
        return False
    return name in env and not env[name]._abstract and not env[name]._transient


class AIPendingAction(models.Model):
    _name = 'ai.pending.action'
    _description = 'AI Agent action awaiting explicit user confirmation'
    _order = 'id desc'

    session_id = fields.Many2one('ai.chat.session', required=True, ondelete='cascade', index=True)
    user_id = fields.Many2one('res.users', required=True, index=True)
    company_id = fields.Many2one('res.company', required=True)
    action_type = fields.Selection(ACTIONS, required=True)
    model_name = fields.Char(required=True)
    record_ids = fields.Json()
    arguments = fields.Json()
    preview = fields.Text()
    state = fields.Selection([
        ('pending', 'Pending'), ('confirmed', 'Confirmed'),
        ('cancelled', 'Cancelled'), ('expired', 'Expired'),
    ], default='pending', required=True, index=True)

    @api.model
    def _enabled(self):
        return self.env['ir.config_parameter'].sudo().get_bool('odoo_ai_chatbot.ai_allow_changes')

    @api.model
    def _propose(self, session, kind, model, domain=None, **args):
        if not self._enabled() or not allowed_model(self.env, model):
            raise AccessError(_("Changes are not allowed."))
        if session.user_id != self.env.user:
            raise AccessError(_("This conversation is private."))
        target = self.env[model]
        if kind == 'method' and (args['method'] not in METHODS or not callable(getattr(target, args['method'], None))):
            raise UserError(_("This workflow is not available."))
        if kind == 'create':
            target.check_access('create')
            records = target
        else:
            limit = 500 if kind in ('update', 'translate') else 200
            records = target.search(domain, limit=limit + 1)
            if not records or len(records) > limit:
                raise UserError(_("Select between 1 and %s records.", limit))
            records.check_access({'activity': 'read', 'delete': 'unlink'}.get(kind, 'write'))
        if kind in ('update', 'create'):
            values = args['values']
            if not values or 'state' in values or any(k not in target._fields for k in values):
                raise UserError(_("Check the fields and use workflow actions for state changes."))
        sample = records[:5].read(['display_name', *args.get('values', {})]) if records else []
        preview = json.dumps({'ids': records.ids, 'sample': sample, **args},
                             ensure_ascii=False, default=str, indent=2)
        # Only the trusted server may store the immutable snapshot. The user has read access.
        self.sudo().create({
            'user_id': self.env.uid, 'session_id': session.id, 'company_id': self.env.company.id,
            'action_type': kind, 'model_name': model, 'record_ids': records.ids,
            'arguments': args, 'preview': preview,
        })
        return 'Proposal created. The user must review it in the panel.'

    @api.model
    def _for_session(self, session):
        proposals = self.search([
            ('session_id', '=', session.id), ('user_id', '=', self.env.uid),
            ('company_id', '=', self.env.company.id), ('state', '=', 'pending'),
            ('create_date', '>=', fields.Datetime.now() - TTL),
        ])
        labels = dict(self._fields['action_type']._description_selection(self.env))
        return [{'id': p.id, 'label': labels[p.action_type], 'model': p.model_name,
                 'count': len(p.record_ids or []) or 1, 'preview': p.preview} for p in proposals]

    @api.model
    def decide(self, session_id, action_id, approve):
        """The sole confirmation endpoint. Never registered as a tool for the model."""
        if type(approve) is not bool or type(action_id) is not int or type(session_id) is not int:
            raise UserError(_("Invalid decision."))
        pending = self.search([('id', '=', action_id), ('session_id', '=', session_id),
                               ('user_id', '=', self.env.uid), ('company_id', '=', self.env.company.id)])
        if not pending or pending.session_id.user_id != self.env.user:
            raise AccessError(_("This conversation is private."))
        pending.lock_for_update()
        if pending.state != 'pending':
            raise UserError(_("This proposal was already processed."))
        if pending.create_date < fields.Datetime.now() - TTL:
            state, message = 'expired', _("Proposal expired. No changes were made.")
        elif not approve:
            state, message = 'cancelled', _("Proposal declined. No changes were made.")
        else:
            message = pending._execute()
            state = 'confirmed'
        pending.sudo().state = state
        self.env['ai.chat.message'].create({
            'session_id': session_id, 'role': 'assistant', 'content': message,
        })
        return {'response': message, 'pending': self._for_session(pending.session_id)}

    def _execute(self):
        self.ensure_one()
        if not self._enabled() or not allowed_model(self.env, self.model_name):
            raise AccessError(_("Changes are not allowed."))
        # Always run business logic with the caller's environment and record rules.
        model = self.env[self.model_name]
        args, kind = self.arguments, self.action_type
        records = model.browse(self.record_ids or []).exists()
        if kind == 'create':
            record = model.create(args['values'])
            return _("Created %s (ID %s).", self.model_name, record.id)
        if not records or records.ids != self.record_ids:
            raise UserError(_("The selection changed. Request a new proposal."))
        records.check_access('read')
        records.check_access({'delete': 'unlink', 'activity': 'read'}.get(kind, 'write'))
        if kind == 'activity':
            self.env['mail.activity'].create({
                'res_model_id': self.env['ir.model']._get(self.model_name).id,
                'res_id': records.id, 'user_id': self.env.uid,
                'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id,
                **args,
            })
        elif kind == 'update':
            records.write(args['values'])
        elif kind == 'translate':
            for rec in records:
                rec.update_field_translations(args['field_name'], args['translations'])
        elif kind == 'delete':
            records.unlink()
        elif kind == 'method' and args['method'] in METHODS:
            result = getattr(records, args['method'])()
            if isinstance(result, dict) and result.get('type') == 'ir.actions.act_window':
                raise UserError(_("This action needs a wizard. Complete it in Odoo."))
        else:
            raise UserError(_("This workflow is not available."))
        return _("Confirmed for %s record(s) of %s.", len(records), self.model_name)
