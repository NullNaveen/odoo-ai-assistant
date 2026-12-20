"""Small synchronous tool-calling adapters. Odoo's cursor stays on its request thread."""
import inspect
import json

import requests

from odoo import _
from odoo.exceptions import UserError


def schema(fn):
    types = {str: 'string', int: 'integer', dict: 'object', list: 'array'}
    params = inspect.signature(fn).parameters
    properties = {}
    for key, param in params.items():
        spec = {'type': types[param.annotation]}
        if param.annotation is list:
            spec['items'] = {} if key == 'domain' else {'type': 'string'}
        properties[key] = spec
    return {
        'name': fn.__name__, 'description': inspect.getdoc(fn),
        'parameters': {'type': 'object', 'properties': properties,
                       'required': [k for k, p in params.items() if p.default is p.empty]},
    }


class Provider:
    def __init__(self, env):
        params = env['ir.config_parameter'].sudo()

        def value(key):
            return params.get_str('odoo_ai_chatbot.' + key).strip()

        self.kind = value('ai_provider') or 'ollama'
        self.model = value('ai_model')
        self.url = value('ai_base_url').rstrip('/')
        self.key = value('ai_api_key')
        if not self.model or (self.kind == 'openai_compatible' and not self.url):
            raise UserError(_("Configure a model and endpoint under Settings → AI Assistant."))
        if self.kind in ('openai', 'anthropic') and not self.key:
            raise UserError(_("Configure an API key under Settings → AI Assistant."))
        if self.kind == 'bedrock':
            try:
                import boto3
                from botocore.config import Config
            except ImportError:
                raise UserError(_("Amazon Bedrock requires the optional boto3 package.")) from None
            self.client = boto3.client(
                'bedrock-runtime', region_name=value('bedrock_region') or 'us-east-1',
                aws_access_key_id=value('bedrock_aws_access_key') or None,
                aws_secret_access_key=value('bedrock_aws_secret_key') or None,
                config=Config(connect_timeout=5, read_timeout=60, retries={'max_attempts': 0}),
            )

    def _post(self, url, payload, headers):
        try:
            response = requests.post(url, json=payload, headers=headers,
                                     timeout=(5, 65), allow_redirects=False)
            if response.status_code != 200:
                raise UserError(_("AI provider returned HTTP %s. Check endpoint, model and credentials.",
                                  response.status_code))
            return response.json()
        except requests.RequestException:
            raise UserError(_("AI provider unavailable. Check the endpoint and network connection.")) from None

    def complete(self, system, messages, tools):
        """Append native assistant turn and return text and (id, name, arguments) tuples."""
        if self.kind == 'anthropic':
            payload = dict(model=self.model, system=system, messages=messages, max_tokens=2048)
            if tools:
                payload['tools'] = [dict(name=t['name'], description=t['description'],
                                         input_schema=t['parameters']) for t in tools]
            blocks = self._post('https://api.anthropic.com/v1/messages', payload, {
                'x-api-key': self.key, 'anthropic-version': '2023-06-01',
            })['content']
            messages.append({'role': 'assistant', 'content': blocks})
            return ''.join(b.get('text', '') for b in blocks), [
                (b['id'], b['name'], b['input']) for b in blocks if b['type'] == 'tool_use'
            ]
        if self.kind == 'bedrock':
            turns = [{**m, 'content': [{'text': m['content']}]} if isinstance(m['content'], str)
                     else m for m in messages]
            options = {}
            if tools:
                options['toolConfig'] = {'tools': [{'toolSpec': dict(
                    name=t['name'], description=t['description'], inputSchema={'json': t['parameters']},
                )} for t in tools]}
            reply = self.client.converse(modelId=self.model, system=[{'text': system}],
                                         messages=turns, **options)['output']['message']
            messages.append(reply)
            return ''.join(b.get('text', '') for b in reply['content']), [
                (b['toolUseId'], b['name'], b['input'])
                for block in reply['content'] if (b := block.get('toolUse'))
            ]

        headers = {'Authorization': 'Bearer ' + self.key} if self.key else {}
        payload = dict(model=self.model, messages=[dict(role='system', content=system), *messages],
                       stream=False)
        if tools:
            payload['tools'] = [{'type': 'function', 'function': t} for t in tools]
        if self.kind == 'ollama':
            url = (self.url or 'http://localhost:11434') + '/api/chat'
            payload.update(think=False, options={'temperature': 0.15, 'num_predict': 2048})
            reply = self._post(url, payload, headers)['message']
        else:
            url = 'https://api.openai.com/v1' if self.kind == 'openai' else self.url
            reply = self._post(url + '/chat/completions', payload, headers)['choices'][0]['message']
        if self.kind == 'ollama':
            messages.append(reply)
        else:
            # Some gateways reject response-only fields such as annotations or refusal
            # when the assistant turn is sent back in the next request.
            turn = {'role': 'assistant', 'content': reply.get('content') or ''}
            if reply.get('tool_calls'):
                turn['tool_calls'] = reply['tool_calls']
            messages.append(turn)
        calls = []
        for call in reply.get('tool_calls') or []:
            function = call['function']
            args = function['arguments']
            calls.append((call.get('id'), function['name'], json.loads(args) if isinstance(args, str) else args))
        return reply.get('content') or '', calls

    def results(self, messages, results):
        if self.kind == 'anthropic':
            messages.append(dict(role='user', content=[
                dict(type='tool_result', tool_use_id=i, content=text) for i, name, text in results
            ]))
        elif self.kind == 'bedrock':
            messages.append(dict(role='user', content=[
                {'toolResult': dict(toolUseId=i, content=[dict(text=text)])} for i, name, text in results
            ]))
        else:
            for i, name, text in results:
                ref = {'tool_name': name} if self.kind == 'ollama' else {'tool_call_id': i}
                messages.append(dict(role='tool', content=text, **ref))
