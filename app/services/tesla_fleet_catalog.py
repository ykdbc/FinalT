"""Tesla Fleet API catalog, verified against the official seven endpoint pages.

Captured 2026-12-12. There are 133 official operations: 72 commands, 27 vehicle,
8 vehicle management, 16 energy, 3 charging, 3 account, 4 partner. Disabled operations remain in the
inventory for auditing; only enabled/user_facing entries can become Live tools.

Parameters are flattened from the official OpenAPI body/query/path schemas.
``vin`` may be omitted and defaults to TESLA_VIN in the dispatcher. Every other
path placeholder must be supplied. ``confirmed`` is deliberately absent: the
router owns confirmation and must execute its stored arguments after consent.
``http_2xx`` acknowledges an accepted REST response, never proves physical effect.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

REGIONAL_BASE_URLS = {
    "CN": "https://fleet-api.prd.cn.vn.cloud.tesla.cn",
    "NA": "https://fleet-api.prd.na.vn.cloud.tesla.com",
    "EU": "https://fleet-api.prd.eu.vn.cloud.tesla.com",
}
TOKEN_URL = "https://fleet-auth.prd.vn.cloud.tesla.com/oauth2/v3/token"
CATALOG_VERSION = "2026-12-12"

FLEET_ENDPOINTS: dict[str, dict[str, Any]] = {'charging_history': {'id': 'charging_history',
                      'official_name': 'charging_history',
                      'method': 'GET',
                      'path': '/api/1/dx/charging/history',
                      'category': 'query',
                      'domain': 'charging',
                      'parameters': {'type': 'object',
                                     'properties': {'vin': {'type': 'string',
                                                            'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                    'startTime': {'type': 'string',
                                                                  'description': '下载充电历史记录的区间的开始时间(例如"2023-07-27T11:43:45-07:00").'},
                                                    'endTime': {'type': 'string',
                                                                'description': '下载充电历史记录的区间的结束时间(例如"2023-07-27T11:43:45-07:00").'},
                                                    'pageNo': {'type': 'integer', 'description': '页号'},
                                                    'pageSize': {'type': 'integer', 'description': '每页数量'},
                                                    'sortBy': {'type': 'string', 'description': '排序依据的字段'},
                                                    'sortOrder': {'type': 'string',
                                                                  'description': '排序顺序 (ASC or DESC).'}},
                                     'required': [],
                                     'additionalProperties': False},
                      'parameter_locations': {'vin': 'query',
                                              'startTime': 'query',
                                              'endTime': 'query',
                                              'pageNo': 'query',
                                              'pageSize': 'query',
                                              'sortBy': 'query',
                                              'sortOrder': 'query'},
                      'scopes': ['vehicle_charging_cmds'],
                      'transport': 'rest',
                      'requires_confirmation': False,
                      'description_zh': '查询充电历史',
                      'examples_zh': ['查一下这辆车最近的充电记录'],
                      'limitations': ['返回分页的充电历史记录。（暂未开放，即将推出）'],
                      'official_description_en': 'Returns the paginated charging history.',
                      'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/charging-endpoints',
                      'source_group': 'charging-endpoints',
                      'user_facing': True,
                      'enabled': True,
                      'token_type': 'user',
                      'success_rule': 'http_2xx',
                      'response_format': 'json'},
 'charging_invoice': {'id': 'charging_invoice',
                      'official_name': 'charging_invoice',
                      'method': 'GET',
                      'path': '/api/1/dx/charging/invoice/{id}',
                      'category': 'query',
                      'domain': 'charging',
                      'parameters': {'type': 'object',
                                     'properties': {'id': {'type': 'string',
                                                           'description': '内容 ID。 '
                                                                          '这可以从[充电历史](/docs/fleet-api/endpoints/charging-endpoints#charging-history)事件的invoices.contentId中获取'}},
                                     'required': ['id'],
                                     'additionalProperties': False},
                      'parameter_locations': {'id': 'path'},
                      'scopes': ['vehicle_charging_cmds'],
                      'transport': 'rest',
                      'requires_confirmation': False,
                      'description_zh': '下载充电账单 PDF',
                      'examples_zh': ['下载这笔充电记录的账单'],
                      'limitations': ['返回 application/pdf 二进制账单，不能按 JSON 车辆数据解析。', '返回收费发票'],
                      'official_description_en': 'Returns a charging invoice pdf for an event from [charging '
                                                 'history](/docs/fleet-api/endpoints/charging-endpoints#charging-history).',
                      'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/charging-endpoints',
                      'source_group': 'charging-endpoints',
                      'user_facing': True,
                      'enabled': True,
                      'token_type': 'user',
                      'success_rule': 'http_2xx',
                      'response_format': 'pdf'},
 'charging_sessions': {'id': 'charging_sessions',
                       'official_name': 'charging_sessions (only for business fleet owners)',
                       'method': 'GET',
                       'path': '/api/1/dx/charging/sessions',
                       'category': 'query',
                       'domain': 'charging',
                       'parameters': {'type': 'object',
                                      'properties': {'vin': {'type': 'string',
                                                             'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                     'date_from': {'type': 'string',
                                                                   'description': '下载充电历史记录的区间的开始时间(例如"2023-07-27T11:43:45-07:00").'},
                                                     'date_to': {'type': 'string',
                                                                 'description': '下载充电历史记录的区间的结束时间(例如"2023-07-27T11:43:45-07:00").'},
                                                     'limit': {'type': 'integer', 'description': '返回总数'},
                                                     'offset': {'type': 'integer', 'description': 'offset'}},
                                      'required': [],
                                      'additionalProperties': False},
                       'parameter_locations': {'vin': 'query',
                                               'date_from': 'query',
                                               'date_to': 'query',
                                               'limit': 'query',
                                               'offset': 'query'},
                       'scopes': [],
                       'transport': 'rest',
                       'requires_confirmation': False,
                       'description_zh': '查询商业车队充电会话',
                       'examples_zh': ['查一下公司车队上周的充电会话'],
                       'limitations': ['仅商业车队；官方使用 ApiClientId 和 ApiClientKey 专用凭据，普通车主 OAuth 授权不足。',
                                       '返回充电Session，包括定价和能源数据。此端点仅适用于拥有车队的企业帐户。（暂未开放，即将推出）'],
                       'official_description_en': 'Returns the charging session information including pricing and '
                                                  'energy data. This endpoint is only available for business '
                                                  'accounts that own a fleet of vehicles.',
                       'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/charging-endpoints',
                       'source_group': 'charging-endpoints',
                       'user_facing': True,
                       'enabled': True,
                       'token_type': 'charging_client',
                       'success_rule': 'http_2xx',
                       'response_format': 'json',
                       'authentication': 'business_fleet_api_credentials'},
 'vehicle_options': {'id': 'vehicle_options',
                     'official_name': 'options',
                     'method': 'GET',
                     'path': '/api/1/dx/vehicles/options',
                     'category': 'query',
                     'domain': 'vehicle',
                     'parameters': {'type': 'object',
                                    'properties': {'vin': {'type': 'string',
                                                           'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                    'required': [],
                                    'additionalProperties': False},
                     'parameter_locations': {'vin': 'query'},
                     'scopes': ['vehicle_device_data'],
                     'transport': 'rest',
                     'requires_confirmation': False,
                     'description_zh': '查询车辆选装配置',
                     'examples_zh': ['查一下这辆车的选装配置'],
                     'limitations': ['返回车辆选项详细信息。（暂未开放，即将推出）'],
                     'official_description_en': 'Returns vehicle option details.',
                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-management',
                     'source_group': 'vehicle-management',
                     'user_facing': True,
                     'enabled': True,
                     'token_type': 'user',
                     'success_rule': 'http_2xx',
                     'response_format': 'json'},
 'vehicle_enterprise_payer': {'id': 'vehicle_enterprise_payer',
                              'official_name': 'enterprise_payer',
                              'method': 'POST',
                              'path': '/api/1/dx/enterprise/v1/{vin}/payer',
                              'category': 'admin',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                            'account_id': {'type': 'string',
                                                                           'description': '将恢复为此付款方类型付款的账户 '
                                                                                          'ID。用于将付款方的实体类型从 PERSON '
                                                                                          '变回 BUSINESS。account_id '
                                                                                          '和 federation_id '
                                                                                          '必须至少存在一个。',
                                                                           'example': '1234567a-1abc-4bf8-94f9-138bbd9977f5',
                                                                           'minLength': 1},
                                                            'federation_id': {'type': 'string',
                                                                              'description': '负责支付此付款类型的个人 '
                                                                                             'Federation '
                                                                                             'ID。用于将付款方的实体类型设置为 '
                                                                                             'PERSON。account_id 和 '
                                                                                             'federation_id '
                                                                                             '必须至少存在一个。',
                                                                              'example': 'abcd1abc-ab1c-4de4-968c-1798c1b58ea0',
                                                                              'minLength': 1},
                                                            'role': {'type': 'string',
                                                                     'description': '该实体将负责支付款项的角色。取值为 CHARGING 或 '
                                                                                    'SUBSCRIPTION 之一。',
                                                                     'example': 'CHARGING',
                                                                     'enum': ['CHARGING', 'SUBSCRIPTION']}},
                                             'required': ['role'],
                                             'additionalProperties': False,
                                             'oneOf': [{'required': ['account_id']},
                                                       {'required': ['federation_id']}]},
                              'parameter_locations': {'vin': 'path',
                                                      'account_id': 'body',
                                                      'federation_id': 'body',
                                                      'role': 'body'},
                              'scopes': ['enterprise_management'],
                              'transport': 'rest',
                              'requires_confirmation': True,
                              'description_zh': '修改企业车辆付款方',
                              'examples_zh': ['把这辆企业车辆的充电付款方设为我指定的账户'],
                              'limitations': ['仅获企业权限的用户授权可用，需 enterprise_management；role 为 CHARGING 或 '
                                              'SUBSCRIPTION。account_id（企业）与 federation_id（个人）必须二选一。修改付款方须先确认；HTTP '
                                              '204 空响应只表示请求已受理。企业账户需具备有效付款方式，否则可能返回 412。',
                                              '给车辆设置付款方角色。'],
                              'official_description_en': 'Set payer roles for a vehicle.',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-management',
                              'source_group': 'vehicle-management',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'http_2xx',
                              'response_format': 'json',
                              'allow_empty_response': True,
                              'expected_http_status': 204},
 'vehicle_enterprise_roles': {'id': 'vehicle_enterprise_roles',
                              'official_name': 'enterprise_roles',
                              'method': 'GET',
                              'path': '/api/1/dx/enterprise/v1/{vin}/roles',
                              'category': 'query',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                             'required': [],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'path'},
                              'scopes': ['user_data', 'enterprise_management'],
                              'transport': 'rest',
                              'requires_confirmation': False,
                              'description_zh': '查询企业车辆角色与付款方',
                              'examples_zh': ['查一下这辆企业车辆的车主驾驶员和付款方'],
                              'limitations': ['仅获企业权限的用户授权可用，同时需要 user_data 与 '
                                              'enterprise_management；返回车主、驾驶员和充电/订阅付款方角色。',
                                              '获取车辆的企业角色。'],
                              'official_description_en': 'Get enterprise roles for a vehicle.',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-management',
                              'source_group': 'vehicle-management',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'http_2xx',
                              'response_format': 'json'},
 'vehicle_pricing': {'id': 'vehicle_pricing',
                     'official_name': 'pricing',
                     'method': 'POST',
                     'path': '/api/1/dx/vehicles/pricing',
                     'category': 'query',
                     'domain': 'vehicle',
                     'parameters': {'type': 'object',
                                    'properties': {'market': {'type': 'string',
                                                              'description': '目标市场的 ISO 3166-1 alpha-2 '
                                                                             '国家代码。支持的市场包括：US、CA、MX、PR、GB、DE、FR、NO、NL、SE、DK、FI、IT、ES、PT、AT、CH、IE、IS、CZ、PL、RO、GR、HR、SI、HU、AU、NZ、AE。',
                                                              'example': 'US',
                                                              'enum': ['US',
                                                                       'CA',
                                                                       'MX',
                                                                       'PR',
                                                                       'GB',
                                                                       'DE',
                                                                       'FR',
                                                                       'NO',
                                                                       'NL',
                                                                       'SE',
                                                                       'DK',
                                                                       'FI',
                                                                       'IT',
                                                                       'ES',
                                                                       'PT',
                                                                       'AT',
                                                                       'CH',
                                                                       'IE',
                                                                       'IS',
                                                                       'CZ',
                                                                       'PL',
                                                                       'RO',
                                                                       'GR',
                                                                       'HR',
                                                                       'SI',
                                                                       'HU',
                                                                       'AU',
                                                                       'NZ',
                                                                       'AE']},
                                                   'model': {'type': 'string',
                                                             'description': '车型代码。取值为 ms、m3、mx、my 或 ct 之一',
                                                             'example': 'ms',
                                                             'enum': ['ms', 'm3', 'mx', 'my', 'ct']},
                                                   'language': {'type': 'string',
                                                                'description': '响应内容的语言代码。必须是指定市场的有效语言（例如，美国为 '
                                                                               'en，德国为 de，法国为 fr）',
                                                                'example': 'en'}},
                                    'required': ['language', 'market', 'model'],
                                    'additionalProperties': False},
                     'parameter_locations': {'market': 'body', 'model': 'body', 'language': 'body'},
                     'scopes': ['vehicle_pricing_info'],
                     'transport': 'rest',
                     'requires_confirmation': False,
                     'description_zh': '查询车型配置价格',
                     'examples_zh': ['查一下美国市场 Model Y 的配置价格'],
                     'limitations': ['仅 partner token，需独立 vehicle_pricing_info scope；这是 POST 查询而非购买操作。支持市场以官方 '
                                     'market 枚举为准，目前不包含 CN，语言必须与市场匹配。',
                                     '返回特定市场中某款车型（号）的定价详情'],
                     'official_description_en': 'Returns pricing details for a vehicle model in a specific '
                                                'market.',
                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-management',
                     'source_group': 'vehicle-management',
                     'user_facing': True,
                     'enabled': True,
                     'token_type': 'partner',
                     'success_rule': 'http_2xx',
                     'response_format': 'json'},
 'vehicle_eligible_subscriptions': {'id': 'vehicle_eligible_subscriptions',
                                    'official_name': 'eligible_subscriptions',
                                    'method': 'GET',
                                    'path': '/api/1/dx/vehicles/subscriptions/eligibility',
                                    'category': 'query',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'}},
                                                   'required': [],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'query'},
                                    'scopes': ['vehicle_device_data'],
                                    'transport': 'rest',
                                    'requires_confirmation': False,
                                    'description_zh': '查询可订阅项目及价格',
                                    'examples_zh': ['看看这辆车现在能订阅哪些服务'],
                                    'limitations': ['仅查询该车辆可用的订阅或升级项目及价格；本接口不购买或订阅任何项目。', '返回符合条件的车辆订阅'],
                                    'official_description_en': 'Returns eligible vehicle subscriptions.',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-management',
                                    'source_group': 'vehicle-management',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'user',
                                    'success_rule': 'http_2xx',
                                    'response_format': 'json'},
 'vehicle_eligible_upgrades': {'id': 'vehicle_eligible_upgrades',
                               'official_name': 'eligible_upgrades',
                               'method': 'GET',
                               'path': '/api/1/dx/vehicles/upgrades/eligibility',
                               'category': 'query',
                               'domain': 'vehicle',
                               'parameters': {'type': 'object',
                                              'properties': {'vin': {'type': 'string',
                                                                     'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                              'required': [],
                                              'additionalProperties': False},
                               'parameter_locations': {'vin': 'query'},
                               'scopes': ['vehicle_device_data'],
                               'transport': 'rest',
                               'requires_confirmation': False,
                               'description_zh': '查询可购买升级及价格',
                               'examples_zh': ['看看这辆车有哪些可购买的升级'],
                               'limitations': ['仅查询该车辆可用的订阅或升级项目及价格；本接口不购买或订阅任何项目。', '返回符合条件的车辆升级。'],
                               'official_description_en': 'Returns eligibile vehicle upgrades.',
                               'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-management',
                               'source_group': 'vehicle-management',
                               'user_facing': True,
                               'enabled': True,
                               'token_type': 'user',
                               'success_rule': 'http_2xx',
                               'response_format': 'json'},
 'vehicle_warranty_details': {'id': 'vehicle_warranty_details',
                              'official_name': 'warranty_details',
                              'method': 'GET',
                              'path': '/api/1/dx/warranty/details',
                              'category': 'query',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                             'required': [],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'query'},
                              'scopes': ['vehicle_device_data'],
                              'transport': 'rest',
                              'requires_confirmation': False,
                              'description_zh': '查询车辆保修详情',
                              'examples_zh': ['看看这辆车还剩哪些保修'],
                              'limitations': ['返回车辆的保修信息。'],
                              'official_description_en': 'Returns the warranty information for a vehicle.',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-management',
                              'source_group': 'vehicle-management',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'http_2xx',
                              'response_format': 'json'},
 'energy_backup': {'id': 'energy_backup',
                   'official_name': 'backup',
                   'method': 'POST',
                   'path': '/api/1/energy_sites/{energy_site_id}/backup',
                   'category': 'control',
                   'domain': 'energy',
                   'parameters': {'type': 'object',
                                  'properties': {'energy_site_id': {'type': 'integer',
                                                                    'description': '能源站点的ID，从/api/1/products端点获取.'},
                                                 'backup_reserve_percent': {'type': 'integer',
                                                                            'description': 'The desired backup '
                                                                                           'reserve percent.',
                                                                            'example': 20,
                                                                            'minimum': 0,
                                                                            'maximum': 100}},
                                  'required': ['backup_reserve_percent', 'energy_site_id'],
                                  'additionalProperties': False},
                   'parameter_locations': {'energy_site_id': 'path', 'backup_reserve_percent': 'body'},
                   'scopes': ['energy_cmds'],
                   'transport': 'rest',
                   'requires_confirmation': True,
                   'description_zh': '设置 Powerwall 备用电量',
                   'examples_zh': ['把家里 Powerwall 备用电量设为百分之二十'],
                   'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                   "Adjust the site's backup reserve.\n"
                                   '\n'
                                   '  Visit '
                                   'https://www.tesla.cn/support/energy/powerwall/mobile-app/powerwall-modes#backup-reserve-anchor '
                                   'for more info.'],
                   'official_description_en': "Adjust the site's backup reserve.\n"
                                              '\n'
                                              '  Visit '
                                              'https://www.tesla.com/support/energy/powerwall/mobile-app/powerwall-modes#backup-reserve-anchor '
                                              'for more info.',
                   'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                   'source_group': 'energy',
                   'user_facing': True,
                   'enabled': True,
                   'token_type': 'user',
                   'success_rule': 'response_code_201',
                   'response_format': 'json',
                   'success_path': 'response.code',
                   'expected_response': {'path': 'response.code', 'equals': 201}},
 'energy_off_grid_vehicle_charging_reserve': {'id': 'energy_off_grid_vehicle_charging_reserve',
                                              'official_name': 'off_grid_vehicle_charging_reserve',
                                              'method': 'POST',
                                              'path': '/api/1/energy_sites/{energy_site_id}/off_grid_vehicle_charging_reserve',
                                              'category': 'control',
                                              'domain': 'energy',
                                              'parameters': {'type': 'object',
                                                             'properties': {'energy_site_id': {'type': 'integer',
                                                                                               'description': '能源站点的ID，从/api/1/products端点获取.'},
                                                                            'off_grid_vehicle_charging_reserve_percent': {'type': 'integer',
                                                                                                                          'description': 'The '
                                                                                                                                         'desired '
                                                                                                                                         'off '
                                                                                                                                         'grid '
                                                                                                                                         'vehicle '
                                                                                                                                         'charging '
                                                                                                                                         'reserve '
                                                                                                                                         'percent.',
                                                                                                                          'example': 20,
                                                                                                                          'minimum': 0,
                                                                                                                          'maximum': 100}},
                                                             'required': ['energy_site_id',
                                                                          'off_grid_vehicle_charging_reserve_percent'],
                                                             'additionalProperties': False},
                                              'parameter_locations': {'energy_site_id': 'path',
                                                                      'off_grid_vehicle_charging_reserve_percent': 'body'},
                                              'scopes': ['energy_cmds'],
                                              'transport': 'rest',
                                              'requires_confirmation': True,
                                              'description_zh': '设置离网车辆充电备用电量',
                                              'examples_zh': ['离网时给家庭备用百分之四十电量'],
                                              'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector '
                                                              '能源产品；普通车辆不等于拥有该能力。',
                                                              "Adjust the site's off-grid vehicle charging backup "
                                                              'reserve.\n'
                                                              '\n'
                                                              '  Visit '
                                                              'https://www.tesla.cn/support/energy/powerwall/mobile-app/vehicle-charging-during-power-outage '
                                                              'for more info.'],
                                              'official_description_en': "Adjust the site's off-grid vehicle "
                                                                         'charging backup reserve.\n'
                                                                         '\n'
                                                                         '  Visit '
                                                                         'https://www.tesla.com/support/energy/powerwall/mobile-app/vehicle-charging-during-power-outage '
                                                                         'for more info.',
                                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                                              'source_group': 'energy',
                                              'user_facing': True,
                                              'enabled': True,
                                              'token_type': 'user',
                                              'success_rule': 'response_code_201',
                                              'response_format': 'json',
                                              'success_path': 'response.code',
                                              'expected_response': {'path': 'response.code', 'equals': 201}},
 'energy_operation': {'id': 'energy_operation',
                      'official_name': 'operation',
                      'method': 'POST',
                      'path': '/api/1/energy_sites/{energy_site_id}/operation',
                      'category': 'control',
                      'domain': 'energy',
                      'parameters': {'type': 'object',
                                     'properties': {'energy_site_id': {'type': 'integer',
                                                                       'description': '能源站点的ID，从/api/1/products端点获取.'},
                                                    'default_real_mode': {'type': 'string',
                                                                          'description': 'The desired operation '
                                                                                         'mode. Use autonomous '
                                                                                         'for time-based control '
                                                                                         'and self_consumption '
                                                                                         'for self-powered mode.',
                                                                          'example': 'autonomous',
                                                                          'enum': ['autonomous',
                                                                                   'self_consumption']}},
                                     'required': ['default_real_mode', 'energy_site_id'],
                                     'additionalProperties': False},
                      'parameter_locations': {'energy_site_id': 'path', 'default_real_mode': 'body'},
                      'scopes': ['energy_cmds'],
                      'transport': 'rest',
                      'requires_confirmation': True,
                      'description_zh': '设置能源站点运行模式',
                      'examples_zh': ['把 Powerwall 切换为按分时电价控制'],
                      'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                      "Set the site's mode.\n"
                                      '\n'
                                      '  Use autonomous for time-based control and self_consumption for '
                                      'self-powered mode.\n'
                                      '  Visit '
                                      'https://www.tesla.cn/support/energy/powerwall/mobile-app/powerwall-modes '
                                      'for more info.'],
                      'official_description_en': "Set the site's mode.\n"
                                                 '\n'
                                                 '  Use autonomous for time-based control and self_consumption '
                                                 'for self-powered mode.\n'
                                                 '  Visit '
                                                 'https://www.tesla.com/support/energy/powerwall/mobile-app/powerwall-modes '
                                                 'for more info.',
                      'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                      'source_group': 'energy',
                      'user_facing': True,
                      'enabled': True,
                      'token_type': 'user',
                      'success_rule': 'response_code_201',
                      'response_format': 'json',
                      'success_path': 'response.code',
                      'expected_response': {'path': 'response.code', 'equals': 201}},
 'energy_storm_mode': {'id': 'energy_storm_mode',
                       'official_name': 'storm_mode',
                       'method': 'POST',
                       'path': '/api/1/energy_sites/{energy_site_id}/storm_mode',
                       'category': 'control',
                       'domain': 'energy',
                       'parameters': {'type': 'object',
                                      'properties': {'energy_site_id': {'type': 'integer',
                                                                        'description': '能源站点的ID，从/api/1/products端点获取.'},
                                                     'enabled': {'type': 'boolean',
                                                                 'description': 'The storm mode participation '
                                                                                'value to set.',
                                                                 'example': True}},
                                      'required': ['enabled', 'energy_site_id'],
                                      'additionalProperties': False},
                       'parameter_locations': {'energy_site_id': 'path', 'enabled': 'body'},
                       'scopes': ['energy_cmds'],
                       'transport': 'rest',
                       'requires_confirmation': True,
                       'description_zh': '切换风暴防护',
                       'examples_zh': ['开启 Powerwall 风暴防护'],
                       'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                       'Update storm watch participation.\n'
                                       '\n'
                                       '  Visit '
                                       'https://www.tesla.cn/support/energy/powerwall/mobile-app/storm-watch for '
                                       'more info.'],
                       'official_description_en': 'Update storm watch participation.\n'
                                                  '\n'
                                                  '  Visit '
                                                  'https://www.tesla.com/support/energy/powerwall/mobile-app/storm-watch '
                                                  'for more info.',
                       'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                       'source_group': 'energy',
                       'user_facing': True,
                       'enabled': True,
                       'token_type': 'user',
                       'success_rule': 'response_code_201',
                       'response_format': 'json',
                       'success_path': 'response.code',
                       'expected_response': {'path': 'response.code', 'equals': 201}},
 'energy_grid_import_export': {'id': 'energy_grid_import_export',
                               'official_name': 'grid_import_export',
                               'method': 'POST',
                               'path': '/api/1/energy_sites/{energy_site_id}/grid_import_export',
                               'category': 'control',
                               'domain': 'energy',
                               'parameters': {'type': 'object',
                                              'properties': {'energy_site_id': {'type': 'integer',
                                                                                'description': '能源站点的ID，从/api/1/products端点获取.'},
                                                             'disallow_charge_from_grid_with_solar_installed': {'type': 'boolean',
                                                                                                                'description': 'The '
                                                                                                                               'desired '
                                                                                                                               'behavior '
                                                                                                                               'towards '
                                                                                                                               'importing '
                                                                                                                               'from '
                                                                                                                               'the '
                                                                                                                               'grid. '
                                                                                                                               'Charging '
                                                                                                                               'from '
                                                                                                                               'the '
                                                                                                                               'grid '
                                                                                                                               'is '
                                                                                                                               'disabled '
                                                                                                                               'when '
                                                                                                                               'set '
                                                                                                                               'to '
                                                                                                                               'true '
                                                                                                                               'and '
                                                                                                                               'enabled '
                                                                                                                               'when '
                                                                                                                               'set '
                                                                                                                               'to '
                                                                                                                               'false.'},
                                                             'customer_preferred_export_rule': {'type': 'string',
                                                                                                'description': 'The '
                                                                                                               'desired '
                                                                                                               'behavior '
                                                                                                               'for '
                                                                                                               'grid '
                                                                                                               'exporting. '
                                                                                                               'The '
                                                                                                               'available '
                                                                                                               'options '
                                                                                                               'are '
                                                                                                               'battery_ok, '
                                                                                                               'pv_only, '
                                                                                                               'and '
                                                                                                               'never.',
                                                                                                'enum': ['battery_ok',
                                                                                                         'pv_only',
                                                                                                         'never']}},
                                              'required': ['energy_site_id'],
                                              'additionalProperties': False},
                               'parameter_locations': {'energy_site_id': 'path',
                                                       'disallow_charge_from_grid_with_solar_installed': 'body',
                                                       'customer_preferred_export_rule': 'body'},
                               'scopes': ['energy_cmds'],
                               'transport': 'rest',
                               'requires_confirmation': True,
                               'description_zh': '设置电网充放电规则',
                               'examples_zh': ['设置太阳能安装后的电网充电和馈电规则'],
                               'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                               'Allow/disallow charging from the grid and exporting energy to the '
                                               'grid.\n'
                                               '\n'
                                               '  Visit '
                                               'https://www.tesla.cn/support/energy/powerwall/mobile-app/powerwall-modes#energy-exports-anchor '
                                               'for more info.'],
                               'official_description_en': 'Allow/disallow charging from the grid and exporting '
                                                          'energy to the grid.\n'
                                                          '\n'
                                                          '  Visit '
                                                          'https://www.tesla.com/support/energy/powerwall/mobile-app/powerwall-modes#energy-exports-anchor '
                                                          'for more info.',
                               'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                               'source_group': 'energy',
                               'user_facing': True,
                               'enabled': True,
                               'token_type': 'user',
                               'success_rule': 'response_code_204',
                               'response_format': 'json',
                               'success_path': 'response.code',
                               'expected_response': {'path': 'response.code', 'equals': 204}},
 'energy_time_of_use_settings': {'id': 'energy_time_of_use_settings',
                                 'official_name': 'time_of_use_settings',
                                 'method': 'POST',
                                 'path': '/api/1/energy_sites/{energy_site_id}/time_of_use_settings',
                                 'category': 'control',
                                 'domain': 'energy',
                                 'parameters': {'type': 'object',
                                                'properties': {'energy_site_id': {'type': 'integer',
                                                                                  'description': '能源站点的ID，从/api/1/products端点获取.'},
                                                               'tou_settings': {'type': 'object',
                                                                                'properties': {'tariff_content_v2': {'type': 'object',
                                                                                                                     'description': 'Tesla '
                                                                                                                                    'tariff '
                                                                                                                                    'JSON；必须包含至少一个 '
                                                                                                                                    'season。保留扩展字段；复杂电价一致性和完整结构仍由 '
                                                                                                                                    'Tesla '
                                                                                                                                    '校验，不能使用空对象。',
                                                                                                                     'additionalProperties': True,
                                                                                                                     'properties': {'seasons': {'type': 'object',
                                                                                                                                                'minProperties': 1,
                                                                                                                                                'additionalProperties': {'type': 'object',
                                                                                                                                                                         'additionalProperties': True},
                                                                                                                                                'description': '至少一个季节；名称可自定义。每个季节的起止月日和分时电价时段须符合 '
                                                                                                                                                               'Tesla '
                                                                                                                                                               '电价结构。'},
                                                                                                                                    'currency': {'type': 'string',
                                                                                                                                                 'enum': ['USD',
                                                                                                                                                          'EUR',
                                                                                                                                                          'GBP']}},
                                                                                                                     'required': ['seasons']}},
                                                                                'required': ['tariff_content_v2'],
                                                                                'additionalProperties': False}},
                                                'required': ['energy_site_id', 'tou_settings'],
                                                'additionalProperties': False},
                                 'parameter_locations': {'energy_site_id': 'path', 'tou_settings': 'body'},
                                 'scopes': ['energy_cmds'],
                                 'transport': 'rest',
                                 'requires_confirmation': True,
                                 'description_zh': '设置分时电价方案',
                                 'examples_zh': ['把我提供的分时电价方案应用到能源站点'],
                                 'limitations': ['需提供官方 tariff JSON；本地只校验已公开的基本字段和至少一个 season，不宣称完整嵌套费率有效性，最终由 '
                                                 'Tesla 校验。',
                                                 '仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                                 '更改住宅的电费时段价格. 如需获取更多信息，请访问 '
                                                 'https://www.tesla.cn/support/energy/powerwall/mobile-app/utility-rate-plans '
                                                 '. 请求体参数中的tou_settings.tariff_content_v2 就是电费时段价格. 范例可见 '
                                                 'https://digitalassets-energy.tesla.cn/raw/upload/app/fleet-api/example-tariff/PGE-EV2-A.json. '
                                                 '在构建请求时，请注意:\n'
                                                 '\n'
                                                 '  需至少创建一个 季度 的价格. '
                                                 '季度可以被随意命名。每个季度包含一年内不同的月份和天数。每个季度内每天不同时段可有不同价格。\n'
                                                 '  demand_charges 标识用电高峰期的额外费用，住宅区一般不缴此费. 普通住宅区应使用 '
                                                 'energy_charges 表明费用.\n'
                                                 '  在 energy_charges 或者 demand_charges 中，ALL规定的费用适用于所有时段. '
                                                 '如果电费价格不安时段变化，请使用ALL表示。\n'
                                                 '  电价可为以下币种: USD, EUR, GBP\n'
                                                 '  电价时段名称可自定义，但仅有有以下可被手机应用展示: ON_PEAK, OFF_PEAK, PARTIAL_PEAK or '
                                                 'SUPER_OFF_PEAK.\n'
                                                 '  电费时段及价格须保证:\n'
                                                 '    \n'
                                                 '      时段不重叠\n'
                                                 '      总时段不留空隙\n'
                                                 '      季度不重叠，总体不留空隙\n'
                                                 '      每组买入卖出价格都需有对应的季节时段\n'
                                                 '      每个季节里的时段都需要有相对应的价格\n'
                                                 '      价格不可为负，系统会把负数自动归零。请使用税后电价\n'
                                                 '      买入价不可以比卖出价格低。如果低，系统自动将买入价调成卖出价'],
                                 'official_description_en': 'Update the time of use settings for the energy site. '
                                                            'Visit '
                                                            'https://www.tesla.com/support/energy/powerwall/mobile-app/utility-rate-plans '
                                                            'for more information about Utility Rate Plans. The '
                                                            'payload for this request that should be passed in '
                                                            'for tou_settings.tariff_content_v2 is a tariff '
                                                            'structure. Visit '
                                                            'https://digitalassets-energy.tesla.com/raw/upload/app/fleet-api/example-tariff/PGE-EV2-A.json '
                                                            'for an example. Please note the following when '
                                                            'creating the payload:\n'
                                                            '\n'
                                                            '  At least one season must be present. Seasons can '
                                                            'have arbitrary names as they are just a way to '
                                                            'distinguish rates for specific times of the year. '
                                                            'Each season contains a tariff period specifying the '
                                                            'start and end months/days along with its time of use '
                                                            'periods.\n'
                                                            '  demand_charges is for tariffs that charge a fee '
                                                            'for peak power consumption. This is not common for '
                                                            'residential systems. Typically residential customers '
                                                            'are only charged for the energy that they consume, '
                                                            'energy_charges should be used in this case.\n'
                                                            '  Prices in ALL in energy_charges or demand_charges '
                                                            'apply to all time periods. It is recommended to use '
                                                            'the ALL field for flat/fixed tariffs instead of '
                                                            'creating tariff periods.\n'
                                                            '  The following are valid currency strings: USD, '
                                                            'EUR, GBP\n'
                                                            '  Time of use labels may be any string but the '
                                                            'mobile app will only support displaying the '
                                                            'following labels: ON_PEAK, OFF_PEAK, PARTIAL_PEAK or '
                                                            'SUPER_OFF_PEAK.\n'
                                                            '  The tariff must pass the following validation '
                                                            'checks:\n'
                                                            '    \n'
                                                            '      No overlaps of time periods\n'
                                                            '      No gaps in time periods\n'
                                                            '      No overlapping seasons or gaps between '
                                                            'seasons\n'
                                                            '      All periods/seasons that have prices defined '
                                                            'have time periods defined\n'
                                                            '      All periods/seasons that have time periods '
                                                            'defined have prices\n'
                                                            '      No negative prices. Negative prices will be '
                                                            'rounded to zero. Therefore use prices that include '
                                                            'taxes. This will limit the frequency of negative '
                                                            'prices occurring. \n'
                                                            '      Buy price should be >= sell price at any given '
                                                            'time. If not, the buy price will be set equal to the '
                                                            'sell price.',
                                 'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                                 'source_group': 'energy',
                                 'user_facing': True,
                                 'enabled': True,
                                 'token_type': 'user',
                                 'success_rule': 'response_code_201',
                                 'response_format': 'json',
                                 'success_path': 'response.response.code',
                                 'expected_response': {'path': 'response.response.code', 'equals': 201}},
 'energy_live_status': {'id': 'energy_live_status',
                        'official_name': 'live_status',
                        'method': 'GET',
                        'path': '/api/1/energy_sites/{energy_site_id}/live_status',
                        'category': 'query',
                        'domain': 'energy',
                        'parameters': {'type': 'object',
                                       'properties': {'energy_site_id': {'type': 'integer',
                                                                         'description': '能源站点的ID，从/api/1/products端点获取.'}},
                                       'required': ['energy_site_id'],
                                       'additionalProperties': False},
                        'parameter_locations': {'energy_site_id': 'path'},
                        'scopes': ['energy_device_data'],
                        'transport': 'rest',
                        'requires_confirmation': False,
                        'description_zh': '查询能源实时状态',
                        'examples_zh': ['看看家里太阳能和 Powerwall 当前功率'],
                        'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                        'Returns the live status of the site (power, state of energy, grid '
                                        'status, storm mode).\n'
                                        '\n'
                                        '  Power values are in watts.\n'
                                        '  Energy values are in watt hours.'],
                        'official_description_en': 'Returns the live status of the site (power, state of energy, '
                                                   'grid status, storm mode).\n'
                                                   '\n'
                                                   '  Power values are in watts.\n'
                                                   '  Energy values are in watt hours.',
                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                        'source_group': 'energy',
                        'user_facing': True,
                        'enabled': True,
                        'token_type': 'user',
                        'success_rule': 'http_2xx',
                        'response_format': 'json'},
 'energy_site_info': {'id': 'energy_site_info',
                      'official_name': 'site_info',
                      'method': 'GET',
                      'path': '/api/1/energy_sites/{energy_site_id}/site_info',
                      'category': 'query',
                      'domain': 'energy',
                      'parameters': {'type': 'object',
                                     'properties': {'energy_site_id': {'type': 'integer',
                                                                       'description': '能源站点的ID，从/api/1/products端点获取.'}},
                                     'required': ['energy_site_id'],
                                     'additionalProperties': False},
                      'parameter_locations': {'energy_site_id': 'path'},
                      'scopes': ['energy_device_data'],
                      'transport': 'rest',
                      'requires_confirmation': False,
                      'description_zh': '查询能源站点信息',
                      'examples_zh': ['查一下家里的能源站点配置'],
                      'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                      'Returns information about the site. Things like assets (has solar, etc), '
                                      'settings (backup reserve, etc), and features (storm_mode_capable, etc).\n'
                                      '\n'
                                      '  Power values are in watts.\n'
                                      '  Energy values are in watt hours.\n'
                                      '  default_real_mode can be autonomous for time-based control and '
                                      'self_consumption for self-powered mode.'],
                      'official_description_en': 'Returns information about the site. Things like assets (has '
                                                 'solar, etc), settings (backup reserve, etc), and features '
                                                 '(storm_mode_capable, etc).\n'
                                                 '\n'
                                                 '  Power values are in watts.\n'
                                                 '  Energy values are in watt hours.\n'
                                                 '  default_real_mode can be autonomous for time-based control '
                                                 'and self_consumption for self-powered mode.',
                      'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                      'source_group': 'energy',
                      'user_facing': True,
                      'enabled': True,
                      'token_type': 'user',
                      'success_rule': 'http_2xx',
                      'response_format': 'json'},
 'energy_site_status': {'id': 'energy_site_status',
                        'official_name': 'site_status',
                        'method': 'GET',
                        'path': '/api/1/energy_sites/{energy_site_id}/site_status',
                        'category': 'query',
                        'domain': 'energy',
                        'parameters': {'type': 'object',
                                       'properties': {'energy_site_id': {'type': 'integer',
                                                                         'description': '能源站点的ID，从/api/1/products端点获取.'}},
                                       'required': ['energy_site_id'],
                                       'additionalProperties': False},
                        'parameter_locations': {'energy_site_id': 'path'},
                        'scopes': ['energy_device_data'],
                        'transport': 'rest',
                        'requires_confirmation': False,
                        'description_zh': '查询能源站点状态',
                        'examples_zh': ['看看家里的能源设备是否在线'],
                        'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                        '返回能源站点状态摘要：电池电量百分比、电池功率、站点名称，以及风暴模式是否开启。\n'
                                        '\n'
                                        '  功率单位为瓦特。\n'
                                        '  storm_mode_enabled 表示风暴模式（Storm Watch）。\n'
                                        '  实时功率和电网状态请使用 live_status。配置信息请使用 site_info。'],
                        'official_description_en': 'Returns a status summary of the energy site: battery percent, '
                                                   'battery power, site name, and whether Storm Watch is on.\n'
                                                   '\n'
                                                   '  Power values are in watts.\n'
                                                   '  storm_mode_enabled is Storm Watch.\n'
                                                   '  For live power and grid state use live_status. For '
                                                   'configuration use site_info.',
                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                        'source_group': 'energy',
                        'user_facing': True,
                        'enabled': True,
                        'token_type': 'user',
                        'success_rule': 'http_2xx',
                        'response_format': 'json'},
 'energy_backup_time_remaining': {'id': 'energy_backup_time_remaining',
                                  'official_name': 'backup_time_remaining',
                                  'method': 'GET',
                                  'path': '/api/1/energy_sites/{energy_site_id}/backup_time_remaining',
                                  'category': 'query',
                                  'domain': 'energy',
                                  'parameters': {'type': 'object',
                                                 'properties': {'energy_site_id': {'type': 'integer',
                                                                                   'description': '能源站点的ID，从/api/1/products端点获取.'}},
                                                 'required': ['energy_site_id'],
                                                 'additionalProperties': False},
                                  'parameter_locations': {'energy_site_id': 'path'},
                                  'scopes': ['energy_device_data'],
                                  'transport': 'rest',
                                  'requires_confirmation': False,
                                  'description_zh': '查询备用供电剩余时间',
                                  'examples_zh': ['停电后 Powerwall 还能供电多久'],
                                  'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                                  '返回电网断电时，家用电池大约还能供电的小时数。\n'
                                                  '\n'
                                                  '  该估算基于剩余电量和近期家用负荷。\n'
                                                  '  值为 42 表示当前没有负荷。Tesla 应用会显示为超过 24 小时。\n'
                                                  '  站点离线时返回 408。'],
                                  'official_description_en': 'Returns estimated hours the home could run on '
                                                             'battery if the grid went down.\n'
                                                             '\n'
                                                             '  The estimate uses remaining energy and recent '
                                                             'home load.\n'
                                                             '  A value of 42 means there is no load. The Tesla '
                                                             'app shows this as more than 24 hours.\n'
                                                             '  Returns 408 when the site is offline.',
                                  'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                                  'source_group': 'energy',
                                  'user_facing': True,
                                  'enabled': True,
                                  'token_type': 'user',
                                  'success_rule': 'http_2xx',
                                  'response_format': 'json'},
 'energy_charger_live_status': {'id': 'energy_charger_live_status',
                                'official_name': 'charger_live_status',
                                'method': 'GET',
                                'path': '/api/1/energy_sites/{energy_site_id}/charger_live_status',
                                'category': 'query',
                                'domain': 'energy',
                                'parameters': {'type': 'object',
                                               'properties': {'energy_site_id': {'type': 'integer',
                                                                                 'description': '能源站点的ID，从/api/1/products端点获取.'}},
                                               'required': ['energy_site_id'],
                                               'additionalProperties': False},
                                'parameter_locations': {'energy_site_id': 'path'},
                                'scopes': ['energy_device_data'],
                                'transport': 'rest',
                                'requires_confirmation': False,
                                'description_zh': '查询 Wall Connector 实时状态',
                                'examples_zh': ['查一下家里 Wall Connector 的状态'],
                                'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                                '返回站点 Wall Connector 和 Wall Box 的实时充电状态和功率。\n'
                                                '\n'
                                                '  wall_connector_power 单位为瓦特。\n'
                                                '  Wall Box 出现在 wall_boxes 下，字段为 charger_state 和 '
                                                'charger_power_watts。'],
                                'official_description_en': 'Returns live charging state and power for Wall '
                                                           'Connectors and Wall Boxes on the site.\n'
                                                           '\n'
                                                           '  wall_connector_power is in watts.\n'
                                                           '  Wall Boxes appear under wall_boxes with '
                                                           'charger_state and charger_power_watts.',
                                'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                                'source_group': 'energy',
                                'user_facing': True,
                                'enabled': True,
                                'token_type': 'user',
                                'success_rule': 'http_2xx',
                                'response_format': 'json'},
 'energy_tariff_rate': {'id': 'energy_tariff_rate',
                        'official_name': 'tariff_rate',
                        'method': 'GET',
                        'path': '/api/1/energy_sites/{energy_site_id}/tariff_rate',
                        'category': 'query',
                        'domain': 'energy',
                        'parameters': {'type': 'object',
                                       'properties': {'energy_site_id': {'type': 'integer',
                                                                         'description': '能源站点的ID，从/api/1/products端点获取.'}},
                                       'required': ['energy_site_id'],
                                       'additionalProperties': False},
                        'parameter_locations': {'energy_site_id': 'path'},
                        'scopes': ['energy_device_data'],
                        'transport': 'rest',
                        'requires_confirmation': False,
                        'description_zh': '查询 Tesla Electric 当前电价',
                        'examples_zh': ['查一下当前 Tesla Electric 电价'],
                        'limitations': ['仅 Tesla Electric 对应站点；HTTP 200 空响应也是官方允许的情况，不代表电价为零。',
                                        '仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                        '返回站点当前配置的电价方案：公用事业公司、套餐名称、币种、分时电价时段以及购电和售电价格。\n'
                                        '\n'
                                        '  Tesla Electric 站点返回空的 200。\n'
                                        '  没有 Powerwall Gateway 的站点返回 400。'],
                        'official_description_en': 'Returns the rate tariff the site is configured with: utility, '
                                                   'plan name, currency, time-of-use periods, and buy and sell '
                                                   'prices.\n'
                                                   '\n'
                                                   '  Tesla Electric sites return an empty 200.\n'
                                                   '  Sites without a Powerwall Gateway return 400.',
                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                        'source_group': 'energy',
                        'user_facing': True,
                        'enabled': True,
                        'token_type': 'user',
                        'success_rule': 'http_2xx',
                        'response_format': 'json',
                        'allow_empty_response': True},
 'energy_backup_history': {'id': 'energy_backup_history',
                           'official_name': 'backup_history',
                           'method': 'GET',
                           'path': '/api/1/energy_sites/{energy_site_id}/calendar_history',
                           'category': 'query',
                           'domain': 'energy',
                           'parameters': {'type': 'object',
                                          'properties': {'energy_site_id': {'type': 'integer',
                                                                            'description': '能源站点的ID，从/api/1/products端点获取.'},
                                                         'kind': {'type': 'string',
                                                                  'description': "要请求的历史记录类型。支持 'backup' 和 "
                                                                                 "'energy'。",
                                                                  'enum': ['backup'],
                                                                  'default': 'backup'},
                                                         'start_date': {'type': 'string',
                                                                        'description': 'Start date of the window '
                                                                                       'to retrieve backup events '
                                                                                       'in RFC3339 format. i.e. '
                                                                                       '2023-01-01T00:00:00-08:00'},
                                                         'end_date': {'type': 'string',
                                                                      'description': 'End date of the window to '
                                                                                     'retrieve backup events in '
                                                                                     'RFC3339 format. i.e. '
                                                                                     '2023-01-01T00:00:00-08:00'},
                                                         'period': {'type': 'string',
                                                                    'description': 'Period of the window to '
                                                                                   'retrieve backup events. This '
                                                                                   'can be day, week, month, '
                                                                                   'year, lifetime and should '
                                                                                   'align with the window '
                                                                                   'requested.'},
                                                         'time_zone': {'type': 'string',
                                                                       'description': 'Timezone of the requested '
                                                                                      'window in IANA name '
                                                                                      'format. i.e. '
                                                                                      "'America/Los_Angeles'"}},
                                          'required': ['end_date',
                                                       'energy_site_id',
                                                       'kind',
                                                       'period',
                                                       'start_date',
                                                       'time_zone'],
                                          'additionalProperties': False},
                           'parameter_locations': {'energy_site_id': 'path',
                                                   'kind': 'query',
                                                   'start_date': 'query',
                                                   'end_date': 'query',
                                                   'period': 'query',
                                                   'time_zone': 'query'},
                           'scopes': ['energy_device_data'],
                           'transport': 'rest',
                           'requires_confirmation': False,
                           'description_zh': '查询备用供电历史',
                           'examples_zh': ['查看这个月的停电备用供电记录'],
                           'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                           'Returns the backup (off-grid) event history of the site in duration '
                                           'of seconds.'],
                           'official_description_en': 'Returns the backup (off-grid) event history of the site in '
                                                      'duration of seconds.',
                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                           'source_group': 'energy',
                           'user_facing': True,
                           'enabled': True,
                           'token_type': 'user',
                           'success_rule': 'http_2xx',
                           'response_format': 'json'},
 'energy_energy_history': {'id': 'energy_energy_history',
                           'official_name': 'energy_history',
                           'method': 'GET',
                           'path': '/api/1/energy_sites/{energy_site_id}/calendar_history',
                           'category': 'query',
                           'domain': 'energy',
                           'parameters': {'type': 'object',
                                          'properties': {'energy_site_id': {'type': 'integer',
                                                                            'description': '能源站点的ID，从/api/1/products端点获取.'},
                                                         'kind': {'type': 'string',
                                                                  'description': "要请求的历史记录类型。支持 'backup' 和 "
                                                                                 "'energy'。",
                                                                  'enum': ['energy'],
                                                                  'default': 'energy'},
                                                         'start_date': {'type': 'string',
                                                                        'description': 'Start date of the window '
                                                                                       'to retrieve backup events '
                                                                                       'in RFC3339 format. i.e. '
                                                                                       '2023-01-01T00:00:00-08:00'},
                                                         'end_date': {'type': 'string',
                                                                      'description': 'End date of the window to '
                                                                                     'retrieve backup events in '
                                                                                     'RFC3339 format. i.e. '
                                                                                     '2023-01-01T00:00:00-08:00'},
                                                         'period': {'type': 'string',
                                                                    'description': 'Period of the window to '
                                                                                   'retrieve backup events. This '
                                                                                   'can be day, week, month, '
                                                                                   'year, lifetime and should '
                                                                                   'align with the window '
                                                                                   'requested.'},
                                                         'time_zone': {'type': 'string',
                                                                       'description': 'Timezone of the requested '
                                                                                      'window in IANA name '
                                                                                      'format. i.e. '
                                                                                      "'America/Los_Angeles'"}},
                                          'required': ['end_date',
                                                       'energy_site_id',
                                                       'kind',
                                                       'period',
                                                       'start_date',
                                                       'time_zone'],
                                          'additionalProperties': False},
                           'parameter_locations': {'energy_site_id': 'path',
                                                   'kind': 'query',
                                                   'start_date': 'query',
                                                   'end_date': 'query',
                                                   'period': 'query',
                                                   'time_zone': 'query'},
                           'scopes': ['energy_device_data'],
                           'transport': 'rest',
                           'requires_confirmation': False,
                           'description_zh': '查询能源流量历史',
                           'examples_zh': ['查看昨天太阳能发电和家庭用电记录'],
                           'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                           'Returns the energy measurements of the site, aggregated to the '
                                           'requested period.\n'
                                           '\n'
                                           '  Energy values are in watt hours.\n'
                                           '  Visit '
                                           'https://www.tesla.cn/support/energy/powerwall/mobile-app/energy-data '
                                           'for more info.'],
                           'official_description_en': 'Returns the energy measurements of the site, aggregated to '
                                                      'the requested period.\n'
                                                      '\n'
                                                      '  Energy values are in watt hours.\n'
                                                      '  Visit '
                                                      'https://www.tesla.com/support/energy/powerwall/mobile-app/energy-data '
                                                      'for more info.',
                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                           'source_group': 'energy',
                           'user_facing': True,
                           'enabled': True,
                           'token_type': 'user',
                           'success_rule': 'http_2xx',
                           'response_format': 'json'},
 'energy_charge_history': {'id': 'energy_charge_history',
                           'official_name': 'charge_history',
                           'method': 'GET',
                           'path': '/api/1/energy_sites/{energy_site_id}/telemetry_history',
                           'category': 'query',
                           'domain': 'energy',
                           'parameters': {'type': 'object',
                                          'properties': {'energy_site_id': {'type': 'integer',
                                                                            'description': '能源站点的ID，从/api/1/products端点获取.'},
                                                         'kind': {'type': 'string',
                                                                  'description': "要请求的历史记录类型。目前仅支持 'charge' 类型。",
                                                                  'enum': ['charge'],
                                                                  'default': 'charge'},
                                                         'start_date': {'type': 'string',
                                                                        'description': 'Start date of the window '
                                                                                       'to retrieve backup events '
                                                                                       'in RFC3339 format. i.e. '
                                                                                       '2023-01-01T00:00:00-08:00'},
                                                         'end_date': {'type': 'string',
                                                                      'description': 'End date of the window to '
                                                                                     'retrieve backup events in '
                                                                                     'RFC3339 format. i.e. '
                                                                                     '2023-01-01T00:00:00-08:00'},
                                                         'time_zone': {'type': 'string',
                                                                       'description': 'Timezone of the requested '
                                                                                      'window in IANA name '
                                                                                      'format. i.e. '
                                                                                      "'America/Los_Angeles'"}},
                                          'required': ['end_date',
                                                       'energy_site_id',
                                                       'kind',
                                                       'start_date',
                                                       'time_zone'],
                                          'additionalProperties': False},
                           'parameter_locations': {'energy_site_id': 'path',
                                                   'kind': 'query',
                                                   'start_date': 'query',
                                                   'end_date': 'query',
                                                   'time_zone': 'query'},
                           'scopes': ['energy_device_data'],
                           'transport': 'rest',
                           'requires_confirmation': False,
                           'description_zh': '查询能源站点充电历史',
                           'examples_zh': ['查看家用充电设备昨天的充电记录'],
                           'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                           'Returns the charging history of a wall connector.\n'
                                           '\n'
                                           '  Energy values are in watt hours.'],
                           'official_description_en': 'Returns the charging history of a wall connector.\n'
                                                      '\n'
                                                      '  Energy values are in watt hours.',
                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                           'source_group': 'energy',
                           'user_facing': True,
                           'enabled': True,
                           'token_type': 'user',
                           'success_rule': 'http_2xx',
                           'response_format': 'json'},
 'partner_register': {'id': 'partner_register',
                      'official_name': 'register',
                      'method': 'POST',
                      'path': '/api/1/partner_accounts',
                      'category': 'admin',
                      'domain': 'admin',
                      'parameters': {'type': 'object',
                                     'properties': {'domain': {'type': 'string',
                                                               'description': '您的域名。您必须在https://\\\\/.well-known/appspecific/com.tesla.3p.public-key.pem托管使用PEM编码的EC公钥。域名必须是小写的，并且与您的应用程序在developer.tesla.cn上的allowed_origins中的域名具有相同的根路径。',
                                                               'example': 'domain.com'}},
                                     'required': ['domain'],
                                     'additionalProperties': False},
                      'parameter_locations': {'domain': 'body'},
                      'scopes': [],
                      'transport': 'rest',
                      'requires_confirmation': True,
                      'description_zh': '注册合作伙伴域名',
                      'examples_zh': ['在所选区域注册我提供的应用域名'],
                      'limitations': ['合作伙伴管理接口使用 client_credentials 的 partner token，并须在每个目标区域分别注册。',
                                      '完成注册合作方账号之后才可以访问API. 每个developer.tesla.cn上的应用程序都必须完成此步骤。 '
                                      '此端点的域名必须与developer.tesla.cn上的allowed_origins的根域匹配。例如: 123.abc.com '
                                      '可用于www.abc.com的allowed_origin。此请求的承载令牌必须是[合作伙伴身份验证令牌](/docs/fleet-api/authentication/overview).使用secp256r1 '
                                      'curve(prime256v1)的PEM编码EC公钥必须托管在https:///.well-known/appspecific/com.tesla.3p.public-key.pem。该公钥将在设备上注册并用于验证[车辆命令代理](https://github.com/teslamotors/vehicle-command)生成的命令。该域名将作为基于移动应用程序的车辆密钥配对过程的一部分显示给用户。此端点需要[合作伙伴身份验证令牌](/docs/fleet-api/authentication/partner-tokens)。'],
                      'official_description_en': 'Registers an existing account before it can be used for general '
                                                 'API access. Each application from developer.tesla.com must '
                                                 'complete this step. The domain for this endpoint must match the '
                                                 'root domain from the allowed_origins on developer.tesla.com. '
                                                 'Ex.: 123.abc.com can be used for an allowed_origin of '
                                                 'www.abc.com.The Bearer token for this request must be a '
                                                 '[partner authentication '
                                                 'token](/docs/fleet-api/authentication/partner-tokens).A '
                                                 'PEM-encoded EC public key using the secp256r1 curve '
                                                 '(prime256v1) must be and remain hosted at '
                                                 'https://\\/.well-known/appspecific/com.tesla.3p.public-key.pem. '
                                                 'This public key will be registered on devices and used to '
                                                 'validate commands that are generated by the [Vehicle Command '
                                                 'Proxy](https://github.com/teslamotors/vehicle-command).The '
                                                 'domain will be displayed to users as part of the '
                                                 'mobile-app-based vehicle key-pairing process.',
                      'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/partner-endpoints',
                      'source_group': 'partner-endpoints',
                      'user_facing': True,
                      'enabled': True,
                      'token_type': 'partner',
                      'success_rule': 'http_2xx',
                      'response_format': 'json'},
 'partner_public_key': {'id': 'partner_public_key',
                        'official_name': 'public_key',
                        'method': 'GET',
                        'path': '/api/1/partner_accounts/public_key',
                        'category': 'query',
                        'domain': 'admin',
                        'parameters': {'type': 'object',
                                       'properties': {'domain': {'type': 'string',
                                                                 'description': 'Partner domain used to validate '
                                                                                'registration flow.'}},
                                       'required': ['domain'],
                                       'additionalProperties': False},
                        'parameter_locations': {'domain': 'query'},
                        'scopes': ['vehicle_device_data', 'vehicle_cmds'],
                        'transport': 'rest',
                        'requires_confirmation': False,
                        'description_zh': '查询合作伙伴公钥',
                        'examples_zh': ['检查这个应用域名登记的公钥'],
                        'limitations': ['合作伙伴管理接口使用 client_credentials 的 partner token，并须在每个目标区域分别注册。',
                                        '返回与域名关联的公钥和账号名称。它可用于确保注册成功。此端点需要[合作伙伴身份验证令牌](/docs/fleet-api/authentication/partner-tokens)。'],
                        'official_description_en': 'Returns the public key and account name associated with a '
                                                   'domain. It can be used to ensure the registration was '
                                                   'successful.\n'
                                                   '\n'
                                                   'This endpoint requires a [partner authentication '
                                                   'token](/docs/fleet-api/authentication/partner-tokens).',
                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/partner-endpoints',
                        'source_group': 'partner-endpoints',
                        'user_facing': True,
                        'enabled': True,
                        'token_type': 'partner',
                        'success_rule': 'http_2xx',
                        'response_format': 'json'},
 'partner_fleet_telemetry_errors': {'id': 'partner_fleet_telemetry_errors',
                                    'official_name': 'fleet_telemetry_errors',
                                    'method': 'GET',
                                    'path': '/api/1/partner_accounts/fleet_telemetry_errors',
                                    'category': 'query',
                                    'domain': 'admin',
                                    'parameters': {'type': 'object',
                                                   'properties': {},
                                                   'required': [],
                                                   'additionalProperties': False},
                                    'parameter_locations': {},
                                    'scopes': ['vehicle_device_data'],
                                    'transport': 'rest',
                                    'requires_confirmation': False,
                                    'description_zh': '查询应用遥测错误',
                                    'examples_zh': ['查看整个应用的车队遥测错误'],
                                    'limitations': ['合作伙伴管理接口使用 client_credentials 的 partner token，并须在每个目标区域分别注册。',
                                                    '返回车辆在收到配置后报告的最近的车队遥测错误。此端点需要[合作伙伴身份验证令牌](/docs/fleet-api/authentication/partner-tokens)。'],
                                    'official_description_en': 'Returns recent fleet telemetry errors reported by '
                                                               'vehicles after receiving the config.\n'
                                                               '\n'
                                                               'This endpoint requires a [partner authentication '
                                                               'token](/docs/fleet-api/authentication/partner-tokens).',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/partner-endpoints',
                                    'source_group': 'partner-endpoints',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'partner',
                                    'success_rule': 'http_2xx',
                                    'response_format': 'json'},
 'partner_fleet_telemetry_error_vins': {'id': 'partner_fleet_telemetry_error_vins',
                                        'official_name': 'fleet_telemetry_error_vins',
                                        'method': 'GET',
                                        'path': '/api/1/partner_accounts/fleet_telemetry_error_vins',
                                        'category': 'query',
                                        'domain': 'admin',
                                        'parameters': {'type': 'object',
                                                       'properties': {},
                                                       'required': [],
                                                       'additionalProperties': False},
                                        'parameter_locations': {},
                                        'scopes': ['vehicle_device_data'],
                                        'transport': 'rest',
                                        'requires_confirmation': False,
                                        'description_zh': '查询发生遥测错误的车辆',
                                        'examples_zh': ['列出这个应用遥测出错的车辆'],
                                        'limitations': ['合作伙伴管理接口使用 client_credentials 的 partner '
                                                        'token，并须在每个目标区域分别注册。',
                                                        '返回最近有车队Telemetry错误的车辆vins的列表此端点需要[合作伙伴身份验证令牌](/docs/fleet-api/authentication/partner-tokens)。'],
                                        'official_description_en': 'Returns a list of vins that have fleet '
                                                                   'telemetry errors reported after receiving the '
                                                                   'config.',
                                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/partner-endpoints',
                                        'source_group': 'partner-endpoints',
                                        'user_facing': True,
                                        'enabled': True,
                                        'token_type': 'partner',
                                        'success_rule': 'http_2xx',
                                        'response_format': 'json'},
 'energy_products': {'id': 'energy_products',
                     'official_name': 'products',
                     'method': 'GET',
                     'path': '/api/1/products',
                     'category': 'query',
                     'domain': 'energy',
                     'parameters': {'type': 'object',
                                    'properties': {},
                                    'required': [],
                                    'additionalProperties': False},
                     'parameter_locations': {},
                     'scopes': ['vehicle_device_data', 'energy_device_data'],
                     'transport': 'rest',
                     'requires_confirmation': False,
                     'description_zh': '查询账户下车辆和能源产品',
                     'examples_zh': ['列出我账户里的车辆和家庭能源设备'],
                     'limitations': ['仅适用于账户下已授权的 Powerwall、太阳能或相应 Wall Connector 能源产品；普通车辆不等于拥有该能力。',
                                     '返回映射到用户的产品。'],
                     'official_description_en': 'Returns products mapped to user.',
                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/energy',
                     'source_group': 'energy',
                     'user_facing': True,
                     'enabled': True,
                     'token_type': 'user',
                     'success_rule': 'http_2xx',
                     'response_format': 'json'},
 'vehicle_share_invites': {'id': 'vehicle_share_invites',
                           'official_name': 'share_invites',
                           'method': 'GET',
                           'path': '/api/1/vehicles/{vin}/invitations',
                           'category': 'query',
                           'domain': 'vehicle',
                           'parameters': {'type': 'object',
                                          'properties': {'vin': {'type': 'string',
                                                                 'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                         'page': {'type': 'integer', 'description': '页号'},
                                                         'per_page': {'type': 'integer', 'description': '每页数量'}},
                                          'required': [],
                                          'additionalProperties': False},
                           'parameter_locations': {'vin': 'path', 'page': 'query', 'per_page': 'query'},
                           'scopes': ['vehicle_device_data'],
                           'transport': 'rest',
                           'requires_confirmation': False,
                           'description_zh': '查询共享驾驶邀请',
                           'examples_zh': ['查看这辆车的驾驶员邀请'],
                           'limitations': ['返回车辆的有效共享邀请。这个端点是分页的，每页最多包含25条记录。'],
                           'official_description_en': 'Returns the active share invites for a vehicle. This '
                                                      'endpoint is paginated with a max page size of 25 records.',
                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                           'source_group': 'vehicle-endpoints',
                           'user_facing': True,
                           'enabled': True,
                           'token_type': 'user',
                           'success_rule': 'http_2xx',
                           'response_format': 'json'},
 'vehicle_share_invites_create': {'id': 'vehicle_share_invites_create',
                                  'official_name': 'share_invites create',
                                  'method': 'POST',
                                  'path': '/api/1/vehicles/{vin}/invitations',
                                  'category': 'control',
                                  'domain': 'vehicle',
                                  'parameters': {'type': 'object',
                                                 'properties': {'vin': {'type': 'string',
                                                                        'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                                'page': {'type': 'integer', 'description': '页号'},
                                                                'per_page': {'type': 'integer',
                                                                             'description': '每页数量'}},
                                                 'required': [],
                                                 'additionalProperties': False},
                                  'parameter_locations': {'vin': 'path', 'page': 'query', 'per_page': 'query'},
                                  'scopes': ['vehicle_cmds'],
                                  'transport': 'rest',
                                  'requires_confirmation': True,
                                  'description_zh': '创建共享驾驶邀请',
                                  'examples_zh': ['为这辆车创建一个驾驶邀请'],
                                  'limitations': ['每个邀请链接仅供一次性使用，并在24小时后过期。\n'
                                                  '  使用邀请的帐户将获得Tesla应用程序对车辆的驾驶员访问权限，从而可以执行以下操作:\n'
                                                  '      \n'
                                                  '          查看车辆的实时位置。\n'
                                                  '          发送远程命令。\n'
                                                  '          将用户的特斯拉个人资料下载到车辆\n'
                                                  '      \n'
                                                  '  \n'
                                                  '  要删除访问权限，请使用撤销API\n'
                                                  '  如果用户没有安装Tesla应用程序，他们将被转跳至网页获得更多指引。\n'
                                                  '  当用户靠近车辆时，可以使用Tesla应用程序将手机设置为钥匙。\n'
                                                  '  Tesla应用程序访问权限提供驾驶员权限，但不包含所有所有者功能。\n'
                                                  '  一次最多可以添加五个驾驶员。\n'
                                                  '  该API不需要车辆在线。'],
                                  'official_description_en': 'Each invite link is for single-use and expires '
                                                             'after 24 hours.\n'
                                                             '  An account that uses the invite will gain Tesla '
                                                             'app access to the vehicle, which allows it to do '
                                                             'the following:\n'
                                                             '      \n'
                                                             '          View the live location of the vehicle.\n'
                                                             '          Send remote commands.\n'
                                                             "          Download the user's Tesla profile to the "
                                                             'vehicle.\n'
                                                             '      \n'
                                                             '  \n'
                                                             '  To remove access, use the revoke API.\n'
                                                             '  If a user does not have the Tesla app installed, '
                                                             'they will be directed to this webpage for '
                                                             'guidance.\n'
                                                             '  A user can set up their phone as key with the '
                                                             'Tesla app when in proximity of the vehicle.\n'
                                                             '  The app access provides DRIVER privileges, which '
                                                             'do not encompass all OWNER features.\n'
                                                             '  Up to five drivers can be added at a time .\n'
                                                             '  This API does not require the car to be online.',
                                  'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                  'source_group': 'vehicle-endpoints',
                                  'user_facing': True,
                                  'enabled': True,
                                  'token_type': 'user',
                                  'success_rule': 'http_2xx',
                                  'response_format': 'json'},
 'vehicle_share_invites_redeem': {'id': 'vehicle_share_invites_redeem',
                                  'official_name': 'share_invites redeem',
                                  'method': 'POST',
                                  'path': '/api/1/invitations/redeem',
                                  'category': 'control',
                                  'domain': 'vehicle',
                                  'parameters': {'type': 'object',
                                                 'properties': {'code': {'type': 'string',
                                                                         'description': 'invitation code'}},
                                                 'required': ['code'],
                                                 'additionalProperties': False},
                                  'parameter_locations': {'code': 'body'},
                                  'scopes': ['vehicle_cmds'],
                                  'transport': 'rest',
                                  'requires_confirmation': True,
                                  'description_zh': '接受共享驾驶邀请',
                                  'examples_zh': ['接受我提供的车辆驾驶邀请'],
                                  'limitations': ['兑换分享邀请。兑换后，该帐户将可以在Tesla应用程序中访问车辆。'],
                                  'official_description_en': 'Redeems a share invite. Once redeemed, the account '
                                                             'will gain access to the vehicle within the Tesla '
                                                             'app.',
                                  'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                  'source_group': 'vehicle-endpoints',
                                  'user_facing': True,
                                  'enabled': True,
                                  'token_type': 'user',
                                  'success_rule': 'http_2xx',
                                  'response_format': 'json'},
 'vehicle_share_invites_revoke': {'id': 'vehicle_share_invites_revoke',
                                  'official_name': 'share_invites revoke',
                                  'method': 'POST',
                                  'path': '/api/1/vehicles/{vin}/invitations/{id}/revoke',
                                  'category': 'control',
                                  'domain': 'vehicle',
                                  'parameters': {'type': 'object',
                                                 'properties': {'vin': {'type': 'string',
                                                                        'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                                'id': {'type': 'string',
                                                                       'description': '将被撤销的功效邀请的id'}},
                                                 'required': ['id'],
                                                 'additionalProperties': False},
                                  'parameter_locations': {'vin': 'path', 'id': 'path'},
                                  'scopes': ['vehicle_cmds'],
                                  'transport': 'rest',
                                  'requires_confirmation': True,
                                  'description_zh': '撤销共享驾驶邀请',
                                  'examples_zh': ['撤销这个未使用的驾驶邀请'],
                                  'limitations': ['撤销共享邀请。这会使共享无效并使链接无效。'],
                                  'official_description_en': 'Revokes a share invite. This invalidates the share '
                                                             'and makes the link invalid.',
                                  'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                  'source_group': 'vehicle-endpoints',
                                  'user_facing': True,
                                  'enabled': True,
                                  'token_type': 'user',
                                  'success_rule': 'http_2xx',
                                  'response_format': 'json'},
 'account_orders': {'id': 'account_orders',
                    'official_name': 'orders',
                    'method': 'GET',
                    'path': '/api/1/users/orders',
                    'category': 'query',
                    'domain': 'account',
                    'parameters': {'type': 'object',
                                   'properties': {},
                                   'required': [],
                                   'additionalProperties': False},
                    'parameter_locations': {},
                    'scopes': ['vehicle_device_data'],
                    'transport': 'rest',
                    'requires_confirmation': False,
                    'description_zh': '查询 Tesla 订单',
                    'examples_zh': ['查一下我的 Tesla 订单'],
                    'limitations': ['返回用户的活跃订单'],
                    'official_description_en': 'Returns the active orders for a user.',
                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/user-endpoints',
                    'source_group': 'user-endpoints',
                    'user_facing': True,
                    'enabled': True,
                    'token_type': 'user',
                    'success_rule': 'http_2xx',
                    'response_format': 'json'},
 'account_me': {'id': 'account_me',
                'official_name': 'me',
                'method': 'GET',
                'path': '/api/1/users/me',
                'category': 'query',
                'domain': 'account',
                'parameters': {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': False},
                'parameter_locations': {},
                'scopes': ['user_data'],
                'transport': 'rest',
                'requires_confirmation': False,
                'description_zh': '查询账户个人信息',
                'examples_zh': ['查看当前授权的 Tesla 账户信息'],
                'limitations': ['返回用户帐户的摘要。'],
                'official_description_en': "Returns a summary of a user's account.",
                'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/user-endpoints',
                'source_group': 'user-endpoints',
                'user_facing': True,
                'enabled': True,
                'token_type': 'user',
                'success_rule': 'http_2xx',
                'response_format': 'json'},
 'account_region': {'id': 'account_region',
                    'official_name': 'region',
                    'method': 'GET',
                    'path': '/api/1/users/region',
                    'category': 'query',
                    'domain': 'account',
                    'parameters': {'type': 'object',
                                   'properties': {},
                                   'required': [],
                                   'additionalProperties': False},
                    'parameter_locations': {},
                    'scopes': ['vehicle_device_data',
                               'vehicle_location',
                               'vehicle_charging_cmds',
                               'vehicle_cmds',
                               'energy_cmds',
                               'energy_device_data',
                               'user_data'],
                    'transport': 'rest',
                    'requires_confirmation': False,
                    'description_zh': '查询账户车辆所属区域',
                    'examples_zh': ['看看我的 Tesla 账户应该连接哪个区域'],
                    'limitations': ['返回用户的区域和对应的Fleet API根URL。不接受任何参数，响应基于身份验证令牌的主题。'],
                    'official_description_en': "Returns a user's region and appropriate fleet-api base URL. "
                                               'Accepts no parameters, response is based on the authentication '
                                               'token subject.',
                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/user-endpoints',
                    'source_group': 'user-endpoints',
                    'user_facing': True,
                    'enabled': True,
                    'token_type': 'user',
                    'success_rule': 'http_2xx',
                    'response_format': 'json'},
 'vehicle_actuate_trunk': {'id': 'vehicle_actuate_trunk',
                           'official_name': 'actuate_trunk',
                           'method': 'POST',
                           'path': '/api/1/vehicles/{vin}/command/actuate_trunk',
                           'category': 'control',
                           'domain': 'vehicle',
                           'parameters': {'type': 'object',
                                          'properties': {'vin': {'type': 'string',
                                                                 'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                         'which_trunk': {'type': 'string',
                                                                         'description': '要启动的躯干。front 或 rear。',
                                                                         'enum': ['front', 'rear']}},
                                          'required': ['which_trunk'],
                                          'additionalProperties': False},
                           'parameter_locations': {'vin': 'path', 'which_trunk': 'body'},
                           'scopes': ['vehicle_cmds'],
                           'transport': 'command_proxy',
                           'requires_confirmation': True,
                           'description_zh': '打开前备箱或后备箱',
                           'examples_zh': ['打开后备箱'],
                           'limitations': ['控制车辆的前备箱(which_trunk: "front")或者后备箱(which_trunk: "rear").'],
                           'official_description_en': 'Controls the front (which_trunk: "front") or rear '
                                                      '(which_trunk: "rear") trunk.',
                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                           'source_group': 'vehicle-commands',
                           'user_facing': True,
                           'enabled': True,
                           'token_type': 'user',
                           'success_rule': 'result_true',
                           'response_format': 'json',
                           'request_example': {'which_trunk': 'front'}},
 'vehicle_add_charge_schedule': {'id': 'vehicle_add_charge_schedule',
                                 'official_name': 'add_charge_schedule',
                                 'method': 'POST',
                                 'path': '/api/1/vehicles/{vin}/command/add_charge_schedule',
                                 'category': 'control',
                                 'domain': 'vehicle',
                                 'parameters': {'type': 'object',
                                                'properties': {'vin': {'type': 'string',
                                                                       'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                               'lat': {'type': 'number',
                                                                       'description': '要使用此时间表，车辆必须处于的纬度。',
                                                                       'minimum': -90,
                                                                       'maximum': 90},
                                                               'lon': {'type': 'number',
                                                                       'description': '要使用此时间表，车辆必须处于的经度。',
                                                                       'minimum': -180,
                                                                       'maximum': 180},
                                                               'id': {'type': 'integer',
                                                                      'description': '与计划一起存储的 ID。'},
                                                               'days_of_week': {'type': 'string',
                                                                                'description': '以逗号分隔的此计划应启用的天数列表。例如："星期四，星期六"。'},
                                                               'start_enabled': {'type': 'boolean',
                                                                                 'description': '车辆是否应在给定的 '
                                                                                                'start_time '
                                                                                                '开始充电。'},
                                                               'start_time': {'type': 'integer',
                                                                              'description': '此时间表开始的分钟数。凌晨 1:05 '
                                                                                             '表示为 65。',
                                                                              'minimum': 0,
                                                                              'maximum': 1439},
                                                               'end_enabled': {'type': 'boolean',
                                                                               'description': '车辆是否应在给定的 end_time '
                                                                                              '后停止充电。'},
                                                               'end_time': {'type': 'integer',
                                                                            'description': '此时间表结束的分钟数。凌晨 1:05 '
                                                                                           '表示为 65。',
                                                                            'minimum': 0,
                                                                            'maximum': 1439},
                                                               'one_time': {'type': 'boolean',
                                                                            'description': '如果这是一次性时间表。'},
                                                               'enabled': {'type': 'boolean',
                                                                           'description': '如果应考虑此时间表执行。'}},
                                                'required': ['days_of_week',
                                                             'enabled',
                                                             'end_enabled',
                                                             'lat',
                                                             'lon',
                                                             'start_enabled'],
                                                'additionalProperties': False},
                                 'parameter_locations': {'vin': 'path',
                                                         'lat': 'body',
                                                         'lon': 'body',
                                                         'id': 'body',
                                                         'days_of_week': 'body',
                                                         'start_enabled': 'body',
                                                         'start_time': 'body',
                                                         'end_enabled': 'body',
                                                         'end_time': 'body',
                                                         'one_time': 'body',
                                                         'enabled': 'body'},
                                 'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                                 'transport': 'command_proxy',
                                 'requires_confirmation': False,
                                 'description_zh': '添加或更新充电计划',
                                 'examples_zh': ['每天晚上十一点在家开始充电'],
                                 'limitations': ['添加车辆充电时间表。'],
                                 'official_description_en': 'Add a schedule for vehicle charging. To view '
                                                            'existing schedules, call the '
                                                            '[vehicle_data](/docs/fleet-api/endpoints/vehicle-endpoints#vehicle-data) '
                                                            'endpoint and request charge_schedule_data.\n'
                                                            '\n'
                                                            'Related: [remove charge '
                                                            'schedule](#remove-charge-schedule)',
                                 'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                 'source_group': 'vehicle-commands',
                                 'user_facing': True,
                                 'enabled': True,
                                 'token_type': 'user',
                                 'success_rule': 'result_true',
                                 'response_format': 'json',
                                 'request_example': {'lat': 37.7576928,
                                                     'lon': -122.4787994,
                                                     'id': 123,
                                                     'days_of_week': 'Monday,Tuesday',
                                                     'start_enabled': True,
                                                     'start_time': 60,
                                                     'end_enabled': True,
                                                     'end_time': 690,
                                                     'one_time': False,
                                                     'enabled': True}},
 'vehicle_add_precondition_schedule': {'id': 'vehicle_add_precondition_schedule',
                                       'official_name': 'add_precondition_schedule',
                                       'method': 'POST',
                                       'path': '/api/1/vehicles/{vin}/command/add_precondition_schedule',
                                       'category': 'control',
                                       'domain': 'vehicle',
                                       'parameters': {'type': 'object',
                                                      'properties': {'vin': {'type': 'string',
                                                                             'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                            'VIN。'},
                                                                     'lat': {'type': 'number',
                                                                             'description': '要使用此计划，车辆必须处于的纬度。',
                                                                             'minimum': -90,
                                                                             'maximum': 90},
                                                                     'lon': {'type': 'number',
                                                                             'description': '要使用此计划，车辆必须处于的经度。',
                                                                             'minimum': -180,
                                                                             'maximum': 180},
                                                                     'id': {'type': 'integer',
                                                                            'description': '与计划一起存储的 ID。'},
                                                                     'days_of_week': {'type': 'string',
                                                                                      'description': '以逗号分隔的此计划应启用的天数列表。例如："星期四，星期六"。'},
                                                                     'precondition_time': {'type': 'integer',
                                                                                           'description': '车辆应在一天中的多少分钟内进行预处理。凌晨 '
                                                                                                          '1:05 '
                                                                                                          '表示为 '
                                                                                                          '65。',
                                                                                           'minimum': 0,
                                                                                           'maximum': 1439},
                                                                     'one_time': {'type': 'boolean',
                                                                                  'description': '如果这是一次性计划。'},
                                                                     'enabled': {'type': 'boolean',
                                                                                 'description': '是否应考虑执行此计划。'}},
                                                      'required': ['days_of_week',
                                                                   'enabled',
                                                                   'lat',
                                                                   'lon',
                                                                   'precondition_time'],
                                                      'additionalProperties': False},
                                       'parameter_locations': {'vin': 'path',
                                                               'lat': 'body',
                                                               'lon': 'body',
                                                               'id': 'body',
                                                               'days_of_week': 'body',
                                                               'precondition_time': 'body',
                                                               'one_time': 'body',
                                                               'enabled': 'body'},
                                       'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                                       'transport': 'command_proxy',
                                       'requires_confirmation': False,
                                       'description_zh': '添加或更新预热计划',
                                       'examples_zh': ['工作日早上八点在家预热'],
                                       'limitations': ['添加预处理计划。'],
                                       'official_description_en': 'Add or modify a preconditioning schedule. To '
                                                                  'view existing schedules, call the '
                                                                  '[vehicle_data](/docs/fleet-api/endpoints/vehicle-endpoints#vehicle-data) '
                                                                  'endpoint and request '
                                                                  'preconditioning_schedule_data.\n'
                                                                  '\n'
                                                                  'Related: [remove precondition '
                                                                  'schedule](#remove-precondition-schedule)',
                                       'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                       'source_group': 'vehicle-commands',
                                       'user_facing': True,
                                       'enabled': True,
                                       'token_type': 'user',
                                       'success_rule': 'result_true',
                                       'response_format': 'json',
                                       'request_example': {'lat': 37.7576928,
                                                           'lon': -122.4787994,
                                                           'id': 123,
                                                           'days_of_week': 'Monday,Thursday',
                                                           'precondition_time': 60,
                                                           'one_time': False,
                                                           'enabled': True}},
 'vehicle_adjust_volume': {'id': 'vehicle_adjust_volume',
                           'official_name': 'adjust_volume',
                           'method': 'POST',
                           'path': '/api/1/vehicles/{vin}/command/adjust_volume',
                           'category': 'control',
                           'domain': 'vehicle',
                           'parameters': {'type': 'object',
                                          'properties': {'vin': {'type': 'string',
                                                                 'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                         'volume': {'type': 'number',
                                                                    'description': 'A floating point number from '
                                                                                   '0.0 to 11.0',
                                                                    'minimum': 0,
                                                                    'maximum': 11}},
                                          'required': ['volume'],
                                          'additionalProperties': False},
                           'parameter_locations': {'vin': 'path', 'volume': 'body'},
                           'scopes': ['vehicle_cmds'],
                           'transport': 'command_proxy',
                           'requires_confirmation': False,
                           'description_zh': '设置车内媒体音量',
                           'examples_zh': ['把车内媒体音量设为三（零到十一）'],
                           'limitations': ['调节车辆媒体播放音量。此命令要求用户在场且启用移动访问。'],
                           'official_description_en': 'Adjusts vehicle media playback volume. This command '
                                                      'requires the user to be present and mobile access to be '
                                                      'enabled.',
                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                           'source_group': 'vehicle-commands',
                           'user_facing': True,
                           'enabled': True,
                           'token_type': 'user',
                           'success_rule': 'result_true',
                           'response_format': 'json',
                           'request_example': {'volume': 1}},
 'vehicle_auto_conditioning_start': {'id': 'vehicle_auto_conditioning_start',
                                     'official_name': 'auto_conditioning_start',
                                     'method': 'POST',
                                     'path': '/api/1/vehicles/{vin}/command/auto_conditioning_start',
                                     'category': 'control',
                                     'domain': 'vehicle',
                                     'parameters': {'type': 'object',
                                                    'properties': {'vin': {'type': 'string',
                                                                           'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                          'VIN。'}},
                                                    'required': [],
                                                    'additionalProperties': False},
                                     'parameter_locations': {'vin': 'path'},
                                     'scopes': ['vehicle_cmds'],
                                     'transport': 'command_proxy',
                                     'requires_confirmation': False,
                                     'description_zh': '开启车内空调',
                                     'examples_zh': ['打开空调'],
                                     'limitations': ['开启车内空调。'],
                                     'official_description_en': 'Starts climate preconditioning.',
                                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                     'source_group': 'vehicle-commands',
                                     'user_facing': True,
                                     'enabled': True,
                                     'token_type': 'user',
                                     'success_rule': 'result_true',
                                     'response_format': 'json',
                                     'request_example': {}},
 'vehicle_auto_conditioning_stop': {'id': 'vehicle_auto_conditioning_stop',
                                    'official_name': 'auto_conditioning_stop',
                                    'method': 'POST',
                                    'path': '/api/1/vehicles/{vin}/command/auto_conditioning_stop',
                                    'category': 'control',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'}},
                                                   'required': [],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'path'},
                                    'scopes': ['vehicle_cmds'],
                                    'transport': 'command_proxy',
                                    'requires_confirmation': False,
                                    'description_zh': '关闭车内空调',
                                    'examples_zh': ['关闭空调'],
                                    'limitations': ['关闭车内空调。'],
                                    'official_description_en': 'Stops climate preconditioning.',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                    'source_group': 'vehicle-commands',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'user',
                                    'success_rule': 'result_true',
                                    'response_format': 'json',
                                    'request_example': {}},
 'vehicle_cancel_software_update': {'id': 'vehicle_cancel_software_update',
                                    'official_name': 'cancel_software_update',
                                    'method': 'POST',
                                    'path': '/api/1/vehicles/{vin}/command/cancel_software_update',
                                    'category': 'control',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'}},
                                                   'required': [],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'path'},
                                    'scopes': ['vehicle_cmds'],
                                    'transport': 'command_proxy',
                                    'requires_confirmation': True,
                                    'description_zh': '取消已安排的软件更新',
                                    'examples_zh': ['取消预约的软件更新'],
                                    'limitations': ['取消安装车辆软件更新的倒计时。车辆开始安装软件后，此操作将不再起作用。'],
                                    'official_description_en': 'Cancels the countdown to install the vehicle '
                                                               'software update. This operation will no longer '
                                                               'work after the vehicle begins the software '
                                                               'installation.',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                    'source_group': 'vehicle-commands',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'user',
                                    'success_rule': 'result_true',
                                    'response_format': 'json',
                                    'request_example': {}},
 'vehicle_charge_max_range': {'id': 'vehicle_charge_max_range',
                              'official_name': 'charge_max_range',
                              'method': 'POST',
                              'path': '/api/1/vehicles/{vin}/command/charge_max_range',
                              'category': 'control',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                             'required': [],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'path'},
                              'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                              'transport': 'command_proxy',
                              'requires_confirmation': False,
                              'description_zh': '设置满电充电上限',
                              'examples_zh': ['这次充到百分之百'],
                              'limitations': ['在最大续航里程模式下充电 -- 我们建议限制在长途旅行时使用此模式。'],
                              'official_description_en': 'Charges in max range mode -- we recommend limiting the '
                                                         'use of this mode to long trips.',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                              'source_group': 'vehicle-commands',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'result_true',
                              'response_format': 'json',
                              'request_example': {}},
 'vehicle_charge_port_door_close': {'id': 'vehicle_charge_port_door_close',
                                    'official_name': 'charge_port_door_close',
                                    'method': 'POST',
                                    'path': '/api/1/vehicles/{vin}/command/charge_port_door_close',
                                    'category': 'control',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'}},
                                                   'required': [],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'path'},
                                    'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                                    'transport': 'command_proxy',
                                    'requires_confirmation': False,
                                    'description_zh': '关闭充电口盖',
                                    'examples_zh': ['关闭充电口'],
                                    'limitations': ['关闭充电口盖。此命令会根据车辆状态返回错误。\n'
                                                    '\n'
                                                    '- 电缆已连接 - 车辆已插入充电电缆。\n'
                                                    '- 非电动充电端口 - 车辆未配备电动充电端口。适用于较老款的Model S和Model X车辆。\n'
                                                    '- 已关闭 - 充电端口门已关闭。'],
                                    'official_description_en': 'Closes the charge port door. This command will '
                                                               'return errors depending on the vehicle state.\n'
                                                               '\n'
                                                               '- cable connected - a charge cable is plugged '
                                                               'into the vehicle.\n'
                                                               '- non-motorized charge port - the vehicle is not '
                                                               'equipped with a motorized charge port. This '
                                                               'applies to older Model S and Model X vehicles.\n'
                                                               '- already closed - the charge port door is '
                                                               'already closed.',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                    'source_group': 'vehicle-commands',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'user',
                                    'success_rule': 'result_true',
                                    'response_format': 'json',
                                    'request_example': {}},
 'vehicle_charge_port_door_open': {'id': 'vehicle_charge_port_door_open',
                                   'official_name': 'charge_port_door_open',
                                   'method': 'POST',
                                   'path': '/api/1/vehicles/{vin}/command/charge_port_door_open',
                                   'category': 'control',
                                   'domain': 'vehicle',
                                   'parameters': {'type': 'object',
                                                  'properties': {'vin': {'type': 'string',
                                                                         'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                        'VIN。'}},
                                                  'required': [],
                                                  'additionalProperties': False},
                                   'parameter_locations': {'vin': 'path'},
                                   'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                                   'transport': 'command_proxy',
                                   'requires_confirmation': False,
                                   'description_zh': '打开充电口盖',
                                   'examples_zh': ['打开充电口'],
                                   'limitations': ['打开充电口盖。此命令会根据车辆状态返回错误。\n'
                                                   '\n'
                                                   '- 洗车模式 - 车辆处于洗车模式。\n'
                                                   '- 不允许 - 车辆的驱动轴已接合或车辆未处于停车状态。'],
                                   'official_description_en': 'Opens the charge port door. This command will '
                                                              'return errors depending on the vehicle state.\n'
                                                              '\n'
                                                              '- car_wash - the vehicle is in car wash mode.\n'
                                                              "- not allowed - the vehicle's drive rail in "
                                                              'engaged or the vehicle is not in park.',
                                   'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                   'source_group': 'vehicle-commands',
                                   'user_facing': True,
                                   'enabled': True,
                                   'token_type': 'user',
                                   'success_rule': 'result_true',
                                   'response_format': 'json',
                                   'request_example': {}},
 'vehicle_charge_standard': {'id': 'vehicle_charge_standard',
                             'official_name': 'charge_standard',
                             'method': 'POST',
                             'path': '/api/1/vehicles/{vin}/command/charge_standard',
                             'category': 'control',
                             'domain': 'vehicle',
                             'parameters': {'type': 'object',
                                            'properties': {'vin': {'type': 'string',
                                                                   'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                            'required': [],
                                            'additionalProperties': False},
                             'parameter_locations': {'vin': 'path'},
                             'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                             'transport': 'command_proxy',
                             'requires_confirmation': False,
                             'description_zh': '恢复标准充电上限',
                             'examples_zh': ['恢复标准充电上限'],
                             'limitations': ['使用标准充电模式充电。如果现有充电限制请求已小于或等于标准/默认充电限制，此命令可能返回 already_started。'],
                             'official_description_en': 'Charges in Standard mode. This command may return '
                                                        'already_started if the existing charge limit request is '
                                                        'already less than or equal to the standard/default '
                                                        'charge limit.',
                             'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                             'source_group': 'vehicle-commands',
                             'user_facing': True,
                             'enabled': True,
                             'token_type': 'user',
                             'success_rule': 'result_true',
                             'response_format': 'json',
                             'request_example': {}},
 'vehicle_charge_start': {'id': 'vehicle_charge_start',
                          'official_name': 'charge_start',
                          'method': 'POST',
                          'path': '/api/1/vehicles/{vin}/command/charge_start',
                          'category': 'control',
                          'domain': 'vehicle',
                          'parameters': {'type': 'object',
                                         'properties': {'vin': {'type': 'string',
                                                                'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                         'required': [],
                                         'additionalProperties': False},
                          'parameter_locations': {'vin': 'path'},
                          'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                          'transport': 'command_proxy',
                          'requires_confirmation': False,
                          'description_zh': '开始充电',
                          'examples_zh': ['开始充电'],
                          'limitations': ['开始车辆充电，如果车辆无法开始充电，此命令可能返回错误。\n'
                                          '\n'
                                          '- 完成 - 车辆已完成充电。\n'
                                          '- 正在充电 - 车辆已在充电。\n'
                                          '- 未连接 - 车辆未连接到充电器。\n'
                                          '- 无电源 - 连接的充电器无法提供电源。\n'
                                          '- 已请求 - 车辆已接收到开始充电请求。'],
                          'official_description_en': 'Starts charging the vehicle. This command may return errors '
                                                     'if the vehicle is unable to begin charging.\n'
                                                     '\n'
                                                     '- complete - the vehicle has already completed charging.\n'
                                                     '- is_charging - the vehicle is already charging.\n'
                                                     '- disconnected - the vehicle is not connected to a '
                                                     'charger.\n'
                                                     '- no_power - the connected charger is unable to provide '
                                                     'power.\n'
                                                     '- requested - the vehicle has already received a start '
                                                     'charge request.',
                          'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                          'source_group': 'vehicle-commands',
                          'user_facing': True,
                          'enabled': True,
                          'token_type': 'user',
                          'success_rule': 'result_true',
                          'response_format': 'json',
                          'request_example': {}},
 'vehicle_charge_stop': {'id': 'vehicle_charge_stop',
                         'official_name': 'charge_stop',
                         'method': 'POST',
                         'path': '/api/1/vehicles/{vin}/command/charge_stop',
                         'category': 'control',
                         'domain': 'vehicle',
                         'parameters': {'type': 'object',
                                        'properties': {'vin': {'type': 'string',
                                                               'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                        'required': [],
                                        'additionalProperties': False},
                         'parameter_locations': {'vin': 'path'},
                         'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                         'transport': 'command_proxy',
                         'requires_confirmation': False,
                         'description_zh': '停止充电',
                         'examples_zh': ['停止充电'],
                         'limitations': ['停止车辆充电。此命令如果车辆当前未在充电，将返回 not_charging。'],
                         'official_description_en': 'Stops charging the vehicle. This command will return '
                                                    'not_charging if the vehicle is not currently charging.',
                         'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                         'source_group': 'vehicle-commands',
                         'user_facing': True,
                         'enabled': True,
                         'token_type': 'user',
                         'success_rule': 'result_true',
                         'response_format': 'json',
                         'request_example': {}},
 'vehicle_clear_pin_to_drive_admin': {'id': 'vehicle_clear_pin_to_drive_admin',
                                      'official_name': 'clear_pin_to_drive_admin',
                                      'method': 'POST',
                                      'path': '/api/1/vehicles/{vin}/command/clear_pin_to_drive_admin',
                                      'category': 'control',
                                      'domain': 'vehicle',
                                      'parameters': {'type': 'object',
                                                     'properties': {'vin': {'type': 'string',
                                                                            'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                           'VIN。'}},
                                                     'required': [],
                                                     'additionalProperties': False},
                                      'parameter_locations': {'vin': 'path'},
                                      'scopes': ['vehicle_cmds'],
                                      'transport': 'command_proxy',
                                      'requires_confirmation': False,
                                      'description_zh': '管理员清除驾驶 PIN',
                                      'examples_zh': ['已按要求排除'],
                                      'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                                      '停用PIN驾驶并重置相关PIN,车辆运行固件版本需高于2023.44。此命令仅适用于车队管理员或所有者。'],
                                      'official_description_en': 'Deactivates PIN to Drive and resets the '
                                                                 'associated PIN for vehicles running firmware '
                                                                 'versions 2023.44+. This command is only '
                                                                 'accessible to fleet managers or owners.',
                                      'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                      'source_group': 'vehicle-commands',
                                      'user_facing': False,
                                      'enabled': False,
                                      'token_type': 'user',
                                      'success_rule': 'result_true',
                                      'response_format': 'json',
                                      'excluded_reason': 'user_explicitly_excluded',
                                      'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                                      'request_example': {}},
 'vehicle_door_lock': {'id': 'vehicle_door_lock',
                       'official_name': 'door_lock',
                       'method': 'POST',
                       'path': '/api/1/vehicles/{vin}/command/door_lock',
                       'category': 'control',
                       'domain': 'vehicle',
                       'parameters': {'type': 'object',
                                      'properties': {'vin': {'type': 'string',
                                                             'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                      'required': [],
                                      'additionalProperties': False},
                       'parameter_locations': {'vin': 'path'},
                       'scopes': ['vehicle_cmds'],
                       'transport': 'command_proxy',
                       'requires_confirmation': False,
                       'description_zh': '锁车',
                       'examples_zh': ['把车锁上'],
                       'limitations': ['锁车门'],
                       'official_description_en': 'Locks the vehicle.',
                       'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                       'source_group': 'vehicle-commands',
                       'user_facing': True,
                       'enabled': True,
                       'token_type': 'user',
                       'success_rule': 'result_true',
                       'response_format': 'json',
                       'request_example': {}},
 'vehicle_door_unlock': {'id': 'vehicle_door_unlock',
                         'official_name': 'door_unlock',
                         'method': 'POST',
                         'path': '/api/1/vehicles/{vin}/command/door_unlock',
                         'category': 'control',
                         'domain': 'vehicle',
                         'parameters': {'type': 'object',
                                        'properties': {'vin': {'type': 'string',
                                                               'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                        'required': [],
                                        'additionalProperties': False},
                         'parameter_locations': {'vin': 'path'},
                         'scopes': ['vehicle_cmds'],
                         'transport': 'command_proxy',
                         'requires_confirmation': True,
                         'description_zh': '解锁车辆',
                         'examples_zh': ['帮我解锁车辆'],
                         'limitations': ['解锁车门'],
                         'official_description_en': 'Unlocks the vehicle.',
                         'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                         'source_group': 'vehicle-commands',
                         'user_facing': True,
                         'enabled': True,
                         'token_type': 'user',
                         'success_rule': 'result_true',
                         'response_format': 'json',
                         'request_example': {}},
 'vehicle_erase_user_data': {'id': 'vehicle_erase_user_data',
                             'official_name': 'erase_user_data',
                             'method': 'POST',
                             'path': '/api/1/vehicles/{vin}/command/erase_user_data',
                             'category': 'control',
                             'domain': 'vehicle',
                             'parameters': {'type': 'object',
                                            'properties': {'vin': {'type': 'string',
                                                                   'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                            'required': [],
                                            'additionalProperties': False},
                             'parameter_locations': {'vin': 'path'},
                             'scopes': ['vehicle_cmds'],
                             'transport': 'command_proxy',
                             'requires_confirmation': False,
                             'description_zh': '删除车辆用户数据',
                             'examples_zh': ['已按要求排除'],
                             'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                             '从用户界面中删除用户数据。车辆必须处于停放状态。'],
                             'official_description_en': "Erases user's data from the user interface. Requires the "
                                                        'vehicle to be parked and in Guest Mode.',
                             'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                             'source_group': 'vehicle-commands',
                             'user_facing': False,
                             'enabled': False,
                             'token_type': 'user',
                             'success_rule': 'result_true',
                             'response_format': 'json',
                             'excluded_reason': 'user_explicitly_excluded',
                             'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                             'request_example': {}},
 'vehicle_flash_lights': {'id': 'vehicle_flash_lights',
                          'official_name': 'flash_lights',
                          'method': 'POST',
                          'path': '/api/1/vehicles/{vin}/command/flash_lights',
                          'category': 'control',
                          'domain': 'vehicle',
                          'parameters': {'type': 'object',
                                         'properties': {'vin': {'type': 'string',
                                                                'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                         'required': [],
                                         'additionalProperties': False},
                          'parameter_locations': {'vin': 'path'},
                          'scopes': ['vehicle_cmds'],
                          'transport': 'command_proxy',
                          'requires_confirmation': False,
                          'description_zh': '闪灯找车',
                          'examples_zh': ['让车闪一下灯'],
                          'limitations': ['车辆前灯短暂闪烁。车辆必须处于驻车状态。'],
                          'official_description_en': 'Briefly flashes the vehicle headlights. Requires the '
                                                     'vehicle to be in park.',
                          'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                          'source_group': 'vehicle-commands',
                          'user_facing': True,
                          'enabled': True,
                          'token_type': 'user',
                          'success_rule': 'result_true',
                          'response_format': 'json',
                          'request_example': {}},
 'vehicle_guest_mode': {'id': 'vehicle_guest_mode',
                        'official_name': 'guest_mode',
                        'method': 'POST',
                        'path': '/api/1/vehicles/{vin}/command/guest_mode',
                        'category': 'control',
                        'domain': 'vehicle',
                        'parameters': {'type': 'object',
                                       'properties': {'vin': {'type': 'string',
                                                              'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                      'enable': {'type': 'boolean'}},
                                       'required': ['enable'],
                                       'additionalProperties': False},
                        'parameter_locations': {'vin': 'path', 'enable': 'body'},
                        'scopes': ['vehicle_cmds'],
                        'transport': 'command_proxy',
                        'requires_confirmation': True,
                        'description_zh': '切换访客模式',
                        'examples_zh': ['开启访客模式'],
                        'limitations': ['限制访客驾驶员使用某些车辆 UI 功能:驾驶员 PIN 码 '
                                        '限速模式手套箱密码添加/删除车辆钥匙编辑车辆昵称允许在车辆上擦除用户数据允许用户使用车辆钥匙卡设置特斯拉手机应用程序访问权限:用户使用钥匙卡解锁或认证车辆启动时，车载触摸屏将提示用户扫描二维码，将其手机设置为车辆钥匙。二维码为一次性使用，10分钟后失效。需要车辆固件版本 '
                                        '2024.14 '
                                        '或更高版本任何扫描该二维码的账号都将能通过特斯拉应用程序访问此车辆，并且该账号的特斯拉个人资料将被下载到车内。特斯拉应用程序访问权限允许用户查看车辆实时位置，发送远程指令，并且在车辆蓝牙范围内将手机设置为钥匙。客人访问权限无法使用某些驾驶员访问功能，例如维修和道路救援。客人访问权限会在以下情况自动移除:使用钥匙卡驾驶车辆。扫描新二维码（一次仅允许一位访客）。客人访问权限已禁用。此外，还可以使用 '
                                        'drivers remove api 端点远程撤销访客访问权限如果用户没有安装应用程序，他们将看到此网页 '
                                        '(https://www.tesla.cn/_gs/test) 为了指导他们完成此过程。'],
                        'official_description_en': 'Restricts certain vehicle UI functionality from guest '
                                                   'users:PIN to DriveSpeed Limit ModeGlovebox PINAdd/Remove '
                                                   'keysChange vehicle nameAllows erase_user_data on the '
                                                   'vehicle.Allows a user to set up Tesla mobile app access with '
                                                   'the vehicle key card:If a user unlocks a vehicle or '
                                                   'authenticates it for drive with a key card, they will receive '
                                                   'a prompt to set up their phone as key by scanning a QR code '
                                                   'on the vehicle touchscreen.The QR code is single-use and '
                                                   'expires after 10 minutes.Requires vehicle firmware version '
                                                   '2024.14+.Any account that scans the QR code will gain Tesla '
                                                   "app access to the vehicle, and download that account's Tesla "
                                                   'profile to the vehicle.Tesla app access allows a user to view '
                                                   'live vehicle location, issue remote commands, and set up '
                                                   'their phone as key within Bluetooth proximity of the '
                                                   'vehicle.Guest access will not have certain driver access '
                                                   'features such as Service and Roadside.Guest access is '
                                                   'automatically removed when:A key card is used to drive the '
                                                   'vehicle.A new QR code is scanned (only one guest is allowed '
                                                   'at a time).Guest Mode is disabled.In addition, one can use '
                                                   'the drivers remove endpoint to remotely revoke guest '
                                                   'access.If a user does not have the app installed, they will '
                                                   'see this webpage (https://www.tesla.com/_gs/test) to guide '
                                                   'them through the process.',
                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                        'source_group': 'vehicle-commands',
                        'user_facing': True,
                        'enabled': True,
                        'token_type': 'user',
                        'success_rule': 'result_true',
                        'response_format': 'json',
                        'request_example': {'enable': True}},
 'vehicle_honk_horn': {'id': 'vehicle_honk_horn',
                       'official_name': 'honk_horn',
                       'method': 'POST',
                       'path': '/api/1/vehicles/{vin}/command/honk_horn',
                       'category': 'control',
                       'domain': 'vehicle',
                       'parameters': {'type': 'object',
                                      'properties': {'vin': {'type': 'string',
                                                             'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                      'required': [],
                                      'additionalProperties': False},
                       'parameter_locations': {'vin': 'path'},
                       'scopes': ['vehicle_cmds'],
                       'transport': 'command_proxy',
                       'requires_confirmation': False,
                       'description_zh': '鸣笛找车',
                       'examples_zh': ['鸣一下笛'],
                       'limitations': ['鸣笛。车辆必须处于驻车状态。'],
                       'official_description_en': 'Honks the vehicle horn. Requires the vehicle to be in park.',
                       'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                       'source_group': 'vehicle-commands',
                       'user_facing': True,
                       'enabled': True,
                       'token_type': 'user',
                       'success_rule': 'result_true',
                       'response_format': 'json',
                       'request_example': {}},
 'vehicle_media_next_fav': {'id': 'vehicle_media_next_fav',
                            'official_name': 'media_next_fav',
                            'method': 'POST',
                            'path': '/api/1/vehicles/{vin}/command/media_next_fav',
                            'category': 'control',
                            'domain': 'vehicle',
                            'parameters': {'type': 'object',
                                           'properties': {'vin': {'type': 'string',
                                                                  'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                           'required': [],
                                           'additionalProperties': False},
                            'parameter_locations': {'vin': 'path'},
                            'scopes': ['vehicle_cmds'],
                            'transport': 'command_proxy',
                            'requires_confirmation': False,
                            'description_zh': '切换下一个收藏媒体',
                            'examples_zh': ['播放下一个收藏电台'],
                            'limitations': ['将媒体播放器前进到下一个最喜欢的曲目。'],
                            'official_description_en': 'Advances media player to next favorite track.',
                            'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                            'source_group': 'vehicle-commands',
                            'user_facing': True,
                            'enabled': True,
                            'token_type': 'user',
                            'success_rule': 'result_true',
                            'response_format': 'json',
                            'request_example': {}},
 'vehicle_media_next_track': {'id': 'vehicle_media_next_track',
                              'official_name': 'media_next_track',
                              'method': 'POST',
                              'path': '/api/1/vehicles/{vin}/command/media_next_track',
                              'category': 'control',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                             'required': [],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'path'},
                              'scopes': ['vehicle_cmds'],
                              'transport': 'command_proxy',
                              'requires_confirmation': False,
                              'description_zh': '切换下一首',
                              'examples_zh': ['下一首'],
                              'limitations': ['将媒体播放器前进到下一个曲目。'],
                              'official_description_en': 'Advances media player to next track.',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                              'source_group': 'vehicle-commands',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'result_true',
                              'response_format': 'json',
                              'request_example': {}},
 'vehicle_media_prev_fav': {'id': 'vehicle_media_prev_fav',
                            'official_name': 'media_prev_fav',
                            'method': 'POST',
                            'path': '/api/1/vehicles/{vin}/command/media_prev_fav',
                            'category': 'control',
                            'domain': 'vehicle',
                            'parameters': {'type': 'object',
                                           'properties': {'vin': {'type': 'string',
                                                                  'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                           'required': [],
                                           'additionalProperties': False},
                            'parameter_locations': {'vin': 'path'},
                            'scopes': ['vehicle_cmds'],
                            'transport': 'command_proxy',
                            'requires_confirmation': False,
                            'description_zh': '切换上一个收藏媒体',
                            'examples_zh': ['播放上一个收藏电台'],
                            'limitations': ['将媒体播放器前进到上一个最喜欢的曲目。'],
                            'official_description_en': 'Advances media player to previous favorite track.',
                            'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                            'source_group': 'vehicle-commands',
                            'user_facing': True,
                            'enabled': True,
                            'token_type': 'user',
                            'success_rule': 'result_true',
                            'response_format': 'json',
                            'request_example': {}},
 'vehicle_media_prev_track': {'id': 'vehicle_media_prev_track',
                              'official_name': 'media_prev_track',
                              'method': 'POST',
                              'path': '/api/1/vehicles/{vin}/command/media_prev_track',
                              'category': 'control',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                             'required': [],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'path'},
                              'scopes': ['vehicle_cmds'],
                              'transport': 'command_proxy',
                              'requires_confirmation': False,
                              'description_zh': '切换上一首',
                              'examples_zh': ['上一首'],
                              'limitations': ['将媒体播放器前进到上一曲目。'],
                              'official_description_en': 'Advances media player to previous track.',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                              'source_group': 'vehicle-commands',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'result_true',
                              'response_format': 'json',
                              'request_example': {}},
 'vehicle_media_toggle_playback': {'id': 'vehicle_media_toggle_playback',
                                   'official_name': 'media_toggle_playback',
                                   'method': 'POST',
                                   'path': '/api/1/vehicles/{vin}/command/media_toggle_playback',
                                   'category': 'control',
                                   'domain': 'vehicle',
                                   'parameters': {'type': 'object',
                                                  'properties': {'vin': {'type': 'string',
                                                                         'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                        'VIN。'}},
                                                  'required': [],
                                                  'additionalProperties': False},
                                   'parameter_locations': {'vin': 'path'},
                                   'scopes': ['vehicle_cmds'],
                                   'transport': 'command_proxy',
                                   'requires_confirmation': False,
                                   'description_zh': '切换媒体播放或暂停',
                                   'examples_zh': ['暂停车里的音乐'],
                                   'limitations': ['切换当前播放/暂停状态。'],
                                   'official_description_en': 'Toggles current play/pause state.',
                                   'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                   'source_group': 'vehicle-commands',
                                   'user_facing': True,
                                   'enabled': True,
                                   'token_type': 'user',
                                   'success_rule': 'result_true',
                                   'response_format': 'json',
                                   'request_example': {}},
 'vehicle_media_volume_down': {'id': 'vehicle_media_volume_down',
                               'official_name': 'media_volume_down',
                               'method': 'POST',
                               'path': '/api/1/vehicles/{vin}/command/media_volume_down',
                               'category': 'control',
                               'domain': 'vehicle',
                               'parameters': {'type': 'object',
                                              'properties': {'vin': {'type': 'string',
                                                                     'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                              'required': [],
                                              'additionalProperties': False},
                               'parameter_locations': {'vin': 'path'},
                               'scopes': ['vehicle_cmds'],
                               'transport': 'command_proxy',
                               'requires_confirmation': False,
                               'description_zh': '降低媒体音量',
                               'examples_zh': ['音量小一点'],
                               'limitations': ['将音量调低一格。'],
                               'official_description_en': 'Turns the volume down by one.',
                               'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                               'source_group': 'vehicle-commands',
                               'user_facing': True,
                               'enabled': True,
                               'token_type': 'user',
                               'success_rule': 'result_true',
                               'response_format': 'json',
                               'request_example': {}},
 'vehicle_media_volume_up': {'id': 'vehicle_media_volume_up',
                             'official_name': 'media_volume_up',
                             'method': 'POST',
                             'path': '/api/1/vehicles/{vin}/command/media_volume_up',
                             'category': 'control',
                             'domain': 'vehicle',
                             'parameters': {'type': 'object',
                                            'properties': {'vin': {'type': 'string',
                                                                   'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                            'required': [],
                                            'additionalProperties': False},
                             'parameter_locations': {'vin': 'path'},
                             'scopes': ['vehicle_cmds'],
                             'transport': 'command_proxy',
                             'requires_confirmation': False,
                             'description_zh': '提高媒体音量',
                             'examples_zh': ['音量大一点'],
                             'limitations': ['将音量调高一格。'],
                             'official_description_en': 'Turns the volume up by one.',
                             'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                             'source_group': 'vehicle-commands',
                             'user_facing': True,
                             'enabled': True,
                             'token_type': 'user',
                             'success_rule': 'result_true',
                             'response_format': 'json',
                             'request_example': {}},
 'vehicle_navigation_gps_request': {'id': 'vehicle_navigation_gps_request',
                                    'official_name': 'navigation_gps_request',
                                    'method': 'POST',
                                    'path': '/api/1/vehicles/{vin}/command/navigation_gps_request',
                                    'category': 'control',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'},
                                                                  'lat': {'type': 'number',
                                                                          'minimum': -90,
                                                                          'maximum': 90},
                                                                  'lon': {'type': 'number',
                                                                          'minimum': -180,
                                                                          'maximum': 180},
                                                                  'order': {'type': 'integer'}},
                                                   'required': ['lat', 'lon', 'order'],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'path',
                                                            'lat': 'body',
                                                            'lon': 'body',
                                                            'order': 'body'},
                                    'scopes': ['vehicle_cmds'],
                                    'transport': 'rest',
                                    'requires_confirmation': False,
                                    'description_zh': '发送 GPS 坐标导航',
                                    'examples_zh': ['导航到北纬三十一点二三、东经一百二十一点四七'],
                                    'limitations': ['官方代理指定此端点使用 Fleet REST；需要车辆及区域实际支持，并检查 Tesla 业务结果。',
                                                    '开始导航到给定坐标。Order 可用于指定多个停靠点的顺序。'],
                                    'official_description_en': 'Start navigation to given coordinates. Order can '
                                                               'be used to specify order of multiple stops.',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                    'source_group': 'vehicle-commands',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'user',
                                    'success_rule': 'result_true',
                                    'response_format': 'json',
                                    'request_example': {'lat': 30.222, 'lon': -97.618, 'order': 1}},
 'vehicle_navigation_request': {'id': 'vehicle_navigation_request',
                                'official_name': 'navigation_request',
                                'method': 'POST',
                                'path': '/api/1/vehicles/{vin}/command/navigation_request',
                                'category': 'control',
                                'domain': 'vehicle',
                                'parameters': {'type': 'object',
                                               'properties': {'vin': {'type': 'string',
                                                                      'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                              'type': {'type': 'string'},
                                                              'value': {'type': 'object',
                                                                        'description': '表示位置共享请求的对象。支持常见的手机平台地图应用共享内容格式。',
                                                                        'additionalProperties': True},
                                                              'locale': {'type': 'string'},
                                                              'timestamp_ms': {'type': 'string'}},
                                               'required': ['locale', 'timestamp_ms', 'type', 'value'],
                                               'additionalProperties': False},
                                'parameter_locations': {'vin': 'path',
                                                        'type': 'body',
                                                        'value': 'body',
                                                        'locale': 'body',
                                                        'timestamp_ms': 'body'},
                                'scopes': ['vehicle_cmds'],
                                'transport': 'command_proxy',
                                'requires_confirmation': False,
                                'description_zh': '发送地点或地址导航',
                                'examples_zh': ['把上海虹桥站发送到车机导航'],
                                'limitations': ['将位置发送至车载导航系统。'],
                                'official_description_en': 'Sends a location to the in-vehicle navigation system.',
                                'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                'source_group': 'vehicle-commands',
                                'user_facing': True,
                                'enabled': True,
                                'token_type': 'user',
                                'success_rule': 'result_true',
                                'response_format': 'json',
                                'request_example': {'type': 'share_ext_content_raw',
                                                    'value': {'android.intent.ACTION': 'android.intent.action.SEND',
                                                              'android.intent.TYPE': 'text/plain',
                                                              'android.intent.TEXT': '3500 Deer Creek Rd, Palo '
                                                                                     'Alto, CA 94304',
                                                              'android.intent.extra.TEXT': '3500 Deer Creek Rd, '
                                                                                           'Palo Alto, CA 94304'},
                                                    'locale': 'en-US',
                                                    'timestamp_ms': '1689291250000'}},
 'vehicle_navigation_sc_request': {'id': 'vehicle_navigation_sc_request',
                                   'official_name': 'navigation_sc_request',
                                   'method': 'POST',
                                   'path': '/api/1/vehicles/{vin}/command/navigation_sc_request',
                                   'category': 'control',
                                   'domain': 'vehicle',
                                   'parameters': {'type': 'object',
                                                  'properties': {'vin': {'type': 'string',
                                                                         'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                        'VIN。'},
                                                                 'id': {'type': 'integer'},
                                                                 'order': {'type': 'integer'}},
                                                  'required': ['id', 'order'],
                                                  'additionalProperties': False},
                                   'parameter_locations': {'vin': 'path', 'id': 'body', 'order': 'body'},
                                   'scopes': ['vehicle_cmds'],
                                   'transport': 'command_proxy',
                                   'requires_confirmation': False,
                                   'description_zh': '发送超级充电站导航',
                                   'examples_zh': ['导航到我选中的超级充电站'],
                                   'limitations': ['导航到超充站点'],
                                   'official_description_en': 'Start navigation to a supercharger.',
                                   'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                   'source_group': 'vehicle-commands',
                                   'user_facing': True,
                                   'enabled': True,
                                   'token_type': 'user',
                                   'success_rule': 'result_true',
                                   'response_format': 'json',
                                   'request_example': {'id': 123, 'order': 1}},
 'vehicle_navigation_waypoints_request': {'id': 'vehicle_navigation_waypoints_request',
                                          'official_name': 'navigation_waypoints_request',
                                          'method': 'POST',
                                          'path': '/api/1/vehicles/{vin}/command/navigation_waypoints_request',
                                          'category': 'control',
                                          'domain': 'vehicle',
                                          'parameters': {'type': 'object',
                                                         'properties': {'vin': {'type': 'string',
                                                                                'description': '车辆 '
                                                                                               'VIN；省略时使用应用中已配置的 '
                                                                                               'VIN。'},
                                                                        'waypoints': {'type': 'string',
                                                                                      'description': '以逗号分隔的字符串 '
                                                                                                     'refId:\\。有关地点 '
                                                                                                     'ID '
                                                                                                     '的更多信息，请访问[此处](https://developers.google.com/maps/documentation/places/web-service/place-id)。'}},
                                                         'required': ['waypoints'],
                                                         'additionalProperties': False},
                                          'parameter_locations': {'vin': 'path', 'waypoints': 'body'},
                                          'scopes': ['vehicle_cmds'],
                                          'transport': 'command_proxy',
                                          'requires_confirmation': False,
                                          'description_zh': '发送多个导航途经点',
                                          'examples_zh': ['把这几个已选地点作为途经点发到车机'],
                                          'limitations': ['向车辆的导航系统发送航点列表。'],
                                          'official_description_en': "Sends a list of waypoints to the vehicle's "
                                                                     'navigation system.',
                                          'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                          'source_group': 'vehicle-commands',
                                          'user_facing': True,
                                          'enabled': True,
                                          'token_type': 'user',
                                          'success_rule': 'result_true',
                                          'response_format': 'json',
                                          'request_example': {'waypoints': 'refId:ChIJIQBpAG2ahYAR_6128GcTUEo,refId:ChIJw____96GhYARCVVwg5cT7c0'}},
 'vehicle_parental_controls_activate': {'id': 'vehicle_parental_controls_activate',
                                        'official_name': 'parental_controls_activate',
                                        'method': 'POST',
                                        'path': '/api/1/vehicles/{vin}/command/parental_controls_activate',
                                        'category': 'control',
                                        'domain': 'vehicle',
                                        'parameters': {'type': 'object',
                                                       'properties': {'vin': {'type': 'string',
                                                                              'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                             'VIN。'},
                                                                      'pin': {'type': 'string',
                                                                              'description': 'Four-digit PIN.'}},
                                                       'required': ['pin'],
                                                       'additionalProperties': False},
                                        'parameter_locations': {'vin': 'path', 'pin': 'body'},
                                        'scopes': ['vehicle_cmds'],
                                        'transport': 'command_proxy',
                                        'requires_confirmation': False,
                                        'description_zh': '启用家长控制并设置 PIN',
                                        'examples_zh': ['已按要求排除'],
                                        'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                                        'Activates Parental Controls with a four-digit PIN. '
                                                        'Unlike Speed Limit Mode, parental controls allow capping '
                                                        'speed without forcing Chill acceleration.\n'
                                                        '\n'
                                                        'parental_controls_enable_setting and '
                                                        'parental_controls_set_speed_limit fail if Parental '
                                                        'Controls is already active. Set them before '
                                                        'activating.If Parental Controls is already active, this '
                                                        'command succeeds when the PIN matches the current PIN.\n'
                                                        '\n'
                                                        'If a PIN was set earlier, use that same PIN when '
                                                        're-enabling (for example after deactivate). Clear a '
                                                        'stored PIN with parental_controls_clear_pin_admin before '
                                                        'choosing a new PIN.'],
                                        'official_description_en': 'Activates Parental Controls with a four-digit '
                                                                   'PIN. Unlike Speed Limit Mode, parental '
                                                                   'controls allow capping speed without forcing '
                                                                   'Chill acceleration.\n'
                                                                   '\n'
                                                                   'parental_controls_enable_setting and '
                                                                   'parental_controls_set_speed_limit fail if '
                                                                   'Parental Controls is already active. Set them '
                                                                   'before activating.If Parental Controls is '
                                                                   'already active, this command succeeds when '
                                                                   'the PIN matches the current PIN.\n'
                                                                   '\n'
                                                                   'If a PIN was set earlier, use that same PIN '
                                                                   'when re-enabling (for example after '
                                                                   'deactivate). Clear a stored PIN with '
                                                                   'parental_controls_clear_pin_admin before '
                                                                   'choosing a new PIN.',
                                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                        'source_group': 'vehicle-commands',
                                        'user_facing': False,
                                        'enabled': False,
                                        'token_type': 'user',
                                        'success_rule': 'result_true',
                                        'response_format': 'json',
                                        'excluded_reason': 'user_explicitly_excluded',
                                        'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                                        'request_example': {'pin': '1234'}},
 'vehicle_parental_controls_clear_pin_admin': {'id': 'vehicle_parental_controls_clear_pin_admin',
                                               'official_name': 'parental_controls_clear_pin_admin',
                                               'method': 'POST',
                                               'path': '/api/1/vehicles/{vin}/command/parental_controls_clear_pin_admin',
                                               'category': 'control',
                                               'domain': 'vehicle',
                                               'parameters': {'type': 'object',
                                                              'properties': {'vin': {'type': 'string',
                                                                                     'description': '车辆 '
                                                                                                    'VIN；省略时使用应用中已配置的 '
                                                                                                    'VIN。'}},
                                                              'required': [],
                                                              'additionalProperties': False},
                                               'parameter_locations': {'vin': 'path'},
                                               'scopes': ['vehicle_cmds'],
                                               'transport': 'command_proxy',
                                               'requires_confirmation': False,
                                               'description_zh': '管理员清除家长控制 PIN',
                                               'examples_zh': ['已按要求排除'],
                                               'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                                               'Clears the stored parental controls PIN without '
                                                               'sending a PIN in the request body. This command '
                                                               'is only accessible to fleet managers or owners.'],
                                               'official_description_en': 'Clears the stored parental controls '
                                                                          'PIN without sending a PIN in the '
                                                                          'request body. This command is only '
                                                                          'accessible to fleet managers or '
                                                                          'owners.',
                                               'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                               'source_group': 'vehicle-commands',
                                               'user_facing': False,
                                               'enabled': False,
                                               'token_type': 'user',
                                               'success_rule': 'result_true',
                                               'response_format': 'json',
                                               'excluded_reason': 'user_explicitly_excluded',
                                               'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                                               'request_example': {}},
 'vehicle_parental_controls_deactivate': {'id': 'vehicle_parental_controls_deactivate',
                                          'official_name': 'parental_controls_deactivate',
                                          'method': 'POST',
                                          'path': '/api/1/vehicles/{vin}/command/parental_controls_deactivate',
                                          'category': 'control',
                                          'domain': 'vehicle',
                                          'parameters': {'type': 'object',
                                                         'properties': {'vin': {'type': 'string',
                                                                                'description': '车辆 '
                                                                                               'VIN；省略时使用应用中已配置的 '
                                                                                               'VIN。'},
                                                                        'pin': {'type': 'string',
                                                                                'description': 'Current '
                                                                                               'four-digit PIN.',
                                                                                'pattern': '^[0-9]{4}$'}},
                                                         'required': ['pin'],
                                                         'additionalProperties': False},
                                          'parameter_locations': {'vin': 'path', 'pin': 'body'},
                                          'scopes': ['vehicle_cmds'],
                                          'transport': 'command_proxy',
                                          'requires_confirmation': True,
                                          'description_zh': '停用家长控制',
                                          'examples_zh': ['验证我提供的现有 PIN 后停用家长控制'],
                                          'limitations': ['Deactivates Parental Controls. Requires the current '
                                                          'four-digit PIN.'],
                                          'official_description_en': 'Deactivates Parental Controls. Requires the '
                                                                     'current four-digit PIN.',
                                          'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                          'source_group': 'vehicle-commands',
                                          'user_facing': True,
                                          'enabled': True,
                                          'token_type': 'user',
                                          'success_rule': 'result_true',
                                          'response_format': 'json',
                                          'request_example': {'pin': '1234'}},
 'vehicle_parental_controls_enable_setting': {'id': 'vehicle_parental_controls_enable_setting',
                                              'official_name': 'parental_controls_enable_setting',
                                              'method': 'POST',
                                              'path': '/api/1/vehicles/{vin}/command/parental_controls_enable_setting',
                                              'category': 'control',
                                              'domain': 'vehicle',
                                              'parameters': {'type': 'object',
                                                             'properties': {'vin': {'type': 'string',
                                                                                    'description': '车辆 '
                                                                                                   'VIN；省略时使用应用中已配置的 '
                                                                                                   'VIN。'},
                                                                            'setting': {'type': 'string',
                                                                                        'description': 'One of '
                                                                                                       'the '
                                                                                                       'available '
                                                                                                       'settings '
                                                                                                       '(case-sensitive): '
                                                                                                       'SpeedLimit, '
                                                                                                       'Acceleration, '
                                                                                                       'SafetyFeatures, '
                                                                                                       'Curfew, '
                                                                                                       'BrowserBlocked, '
                                                                                                       'TheaterBlocked, '
                                                                                                       'or '
                                                                                                       'ArcadeBlocked.',
                                                                                        'enum': ['SpeedLimit',
                                                                                                 'Acceleration',
                                                                                                 'SafetyFeatures',
                                                                                                 'Curfew',
                                                                                                 'BrowserBlocked',
                                                                                                 'TheaterBlocked',
                                                                                                 'ArcadeBlocked']},
                                                                            'enable': {'type': 'boolean',
                                                                                       'description': 'true to '
                                                                                                      'enable the '
                                                                                                      'setting, '
                                                                                                      'false to '
                                                                                                      'disable.'}},
                                                             'required': ['enable', 'setting'],
                                                             'additionalProperties': False},
                                              'parameter_locations': {'vin': 'path',
                                                                      'setting': 'body',
                                                                      'enable': 'body'},
                                              'scopes': ['vehicle_cmds'],
                                              'transport': 'command_proxy',
                                              'requires_confirmation': True,
                                              'description_zh': '设置家长控制选项',
                                              'examples_zh': ['开启家长控制里的夜间行驶提醒'],
                                              'limitations': ['Enables or disables an individual parental '
                                                              'controls setting while Parental Controls is not '
                                                              'active. Fails with reason parental_controls_active '
                                                              'if Parental Controls is already active — configure '
                                                              'settings (including speed limit) before '
                                                              'activating. Request body includes setting and '
                                                              'enable only.'],
                                              'official_description_en': 'Enables or disables an individual '
                                                                         'parental controls setting while '
                                                                         'Parental Controls is not active. Fails '
                                                                         'with reason parental_controls_active if '
                                                                         'Parental Controls is already active — '
                                                                         'configure settings (including speed '
                                                                         'limit) before activating. Request body '
                                                                         'includes setting and enable only.',
                                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                              'source_group': 'vehicle-commands',
                                              'user_facing': True,
                                              'enabled': True,
                                              'token_type': 'user',
                                              'success_rule': 'result_true',
                                              'response_format': 'json',
                                              'request_example': {'setting': 'SpeedLimit', 'enable': True}},
 'vehicle_parental_controls_set_speed_limit': {'id': 'vehicle_parental_controls_set_speed_limit',
                                               'official_name': 'parental_controls_set_speed_limit',
                                               'method': 'POST',
                                               'path': '/api/1/vehicles/{vin}/command/parental_controls_set_speed_limit',
                                               'category': 'control',
                                               'domain': 'vehicle',
                                               'parameters': {'type': 'object',
                                                              'properties': {'vin': {'type': 'string',
                                                                                     'description': '车辆 '
                                                                                                    'VIN；省略时使用应用中已配置的 '
                                                                                                    'VIN。'},
                                                                             'limit_mph': {'type': 'integer'}},
                                                              'required': ['limit_mph'],
                                                              'additionalProperties': False},
                                               'parameter_locations': {'vin': 'path', 'limit_mph': 'body'},
                                               'scopes': ['vehicle_cmds'],
                                               'transport': 'command_proxy',
                                               'requires_confirmation': True,
                                               'description_zh': '设置家长控制速度上限',
                                               'examples_zh': ['把家长控制限速设为每小时六十英里'],
                                               'limitations': ['Sets the parental controls speed limit in miles '
                                                               'per hour. Enable the SpeedLimit setting with '
                                                               'parental_controls_enable_setting while Parental '
                                                               'Controls is not active, then activate Parental '
                                                               'Controls when configuration is complete.'],
                                               'official_description_en': 'Sets the parental controls speed limit '
                                                                          'in miles per hour. Enable the '
                                                                          'SpeedLimit setting with '
                                                                          'parental_controls_enable_setting while '
                                                                          'Parental Controls is not active, then '
                                                                          'activate Parental Controls when '
                                                                          'configuration is complete.',
                                               'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                               'source_group': 'vehicle-commands',
                                               'user_facing': True,
                                               'enabled': True,
                                               'token_type': 'user',
                                               'success_rule': 'result_true',
                                               'response_format': 'json',
                                               'request_example': {'limit_mph': 65}},
 'vehicle_remote_auto_seat_climate_request': {'id': 'vehicle_remote_auto_seat_climate_request',
                                              'official_name': 'remote_auto_seat_climate_request',
                                              'method': 'POST',
                                              'path': '/api/1/vehicles/{vin}/command/remote_auto_seat_climate_request',
                                              'category': 'control',
                                              'domain': 'vehicle',
                                              'parameters': {'type': 'object',
                                                             'properties': {'vin': {'type': 'string',
                                                                                    'description': '车辆 '
                                                                                                   'VIN；省略时使用应用中已配置的 '
                                                                                                   'VIN。'},
                                                                            'auto_seat_position': {'type': 'integer'},
                                                                            'auto_climate_on': {'type': 'boolean'}},
                                                             'required': ['auto_climate_on', 'auto_seat_position'],
                                                             'additionalProperties': False},
                                              'parameter_locations': {'vin': 'path',
                                                                      'auto_seat_position': 'body',
                                                                      'auto_climate_on': 'body'},
                                              'scopes': ['vehicle_cmds'],
                                              'transport': 'command_proxy',
                                              'requires_confirmation': False,
                                              'description_zh': '切换座椅自动温控',
                                              'examples_zh': ['打开主驾座椅自动温控'],
                                              'limitations': ['设置自动座椅加热和冷却。需要开启 '
                                                              '[预处理](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                              '或气候保持器。'],
                                              'official_description_en': 'Sets automatic seat heating and '
                                                                         'cooling. Requires '
                                                                         '[preconditioning](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                                         'or climate keeper to be on.',
                                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                              'source_group': 'vehicle-commands',
                                              'user_facing': True,
                                              'enabled': True,
                                              'token_type': 'user',
                                              'success_rule': 'result_true',
                                              'response_format': 'json',
                                              'request_example': {'auto_seat_position': 1,
                                                                  'auto_climate_on': True}},
 'vehicle_remote_auto_steering_wheel_heat_climate_request': {'id': 'vehicle_remote_auto_steering_wheel_heat_climate_request',
                                                             'official_name': 'remote_auto_steering_wheel_heat_climate_request',
                                                             'method': 'POST',
                                                             'path': '/api/1/vehicles/{vin}/command/remote_auto_steering_wheel_heat_climate_request',
                                                             'category': 'control',
                                                             'domain': 'vehicle',
                                                             'parameters': {'type': 'object',
                                                                            'properties': {'vin': {'type': 'string',
                                                                                                   'description': '车辆 '
                                                                                                                  'VIN；省略时使用应用中已配置的 '
                                                                                                                  'VIN。'},
                                                                                           'on': {'type': 'boolean'}},
                                                                            'required': ['on'],
                                                                            'additionalProperties': False},
                                                             'parameter_locations': {'vin': 'path', 'on': 'body'},
                                                             'scopes': ['vehicle_cmds'],
                                                             'transport': 'command_proxy',
                                                             'requires_confirmation': False,
                                                             'description_zh': '切换方向盘自动加热',
                                                             'examples_zh': ['打开方向盘自动加热'],
                                                             'limitations': ['设置自动方向盘加热开/关。需要开启 '
                                                                             '[预处理](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                                             '或气候保持器。'],
                                                             'official_description_en': 'Sets automatic steering '
                                                                                        'wheel heating on/off. '
                                                                                        'Requires '
                                                                                        '[preconditioning](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                                                        'or climate keeper to be '
                                                                                        'on.',
                                                             'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                                             'source_group': 'vehicle-commands',
                                                             'user_facing': True,
                                                             'enabled': True,
                                                             'token_type': 'user',
                                                             'success_rule': 'result_true',
                                                             'response_format': 'json',
                                                             'request_example': {'on': True}},
 'vehicle_remote_boombox': {'id': 'vehicle_remote_boombox',
                            'official_name': 'remote_boombox',
                            'method': 'POST',
                            'path': '/api/1/vehicles/{vin}/command/remote_boombox',
                            'category': 'control',
                            'domain': 'vehicle',
                            'parameters': {'type': 'object',
                                           'properties': {'vin': {'type': 'string',
                                                                  'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                          'sound': {'type': 'integer', 'enum': [0, 2000]}},
                                           'required': ['sound'],
                                           'additionalProperties': False},
                            'parameter_locations': {'vin': 'path', 'sound': 'body'},
                            'scopes': ['vehicle_cmds'],
                            'transport': 'command_proxy',
                            'requires_confirmation': False,
                            'description_zh': '播放车外扬声器声音',
                            'examples_zh': ['播放找车提示音'],
                            'limitations': ['官方车辆命令代理尚未实现此操作；REST 不能作为签名协议的可靠替代。本应用登记其官方定义，但当前明确拒绝执行，不能宣称已播放。',
                                            '在车辆外部扬声器播放声音。\n\n声音ID：\n\n- 0：随机放屁\n\n- 2000：定位哔声'],
                            'official_description_en': 'Plays a sound through the vehicle external speaker.\n'
                                                       '\n'
                                                       'Sound IDs:\n'
                                                       '\n'
                                                       '- 0: random fart\n'
                                                       '\n'
                                                       '- 2000: locate ping',
                            'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                            'source_group': 'vehicle-commands',
                            'user_facing': True,
                            'enabled': True,
                            'token_type': 'user',
                            'success_rule': 'result_true',
                            'response_format': 'json',
                            'capability_available': False,
                            'unavailable_reason': 'Tesla 官方命令代理尚未实现 remote_boombox，不能可靠执行。',
                            'capability_sources': ['https://github.com/teslamotors/vehicle-command/blob/main/pkg/proxy/command.go',
                                                   'https://github.com/teslamotors/vehicle-command/issues/411'],
                            'request_example': {'sound': 2000}},
 'vehicle_remote_seat_cooler_request': {'id': 'vehicle_remote_seat_cooler_request',
                                        'official_name': 'remote_seat_cooler_request',
                                        'method': 'POST',
                                        'path': '/api/1/vehicles/{vin}/command/remote_seat_cooler_request',
                                        'category': 'control',
                                        'domain': 'vehicle',
                                        'parameters': {'type': 'object',
                                                       'properties': {'vin': {'type': 'string',
                                                                              'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                             'VIN。'},
                                                                      'seat_position': {'type': 'integer',
                                                                                        'description': '设置冷却的座位。\n'
                                                                                                       '\n'
                                                                                                       '- 1: 前左\n'
                                                                                                       '\n'
                                                                                                       '- 2: 前右',
                                                                                        'enum': [1, 2]},
                                                                      'seat_cooler_level': {'type': 'integer',
                                                                                            'description': '冷却级别。\n'
                                                                                                           '\n'
                                                                                                           '- 0: '
                                                                                                           '关闭\n'
                                                                                                           '\n'
                                                                                                           '- 1: '
                                                                                                           '低\n'
                                                                                                           '\n'
                                                                                                           '- 2: '
                                                                                                           '中\n'
                                                                                                           '\n'
                                                                                                           '- 3: '
                                                                                                           '高',
                                                                                            'enum': [0, 1, 2, 3]}},
                                                       'required': ['seat_cooler_level', 'seat_position'],
                                                       'additionalProperties': False},
                                        'parameter_locations': {'vin': 'path',
                                                                'seat_position': 'body',
                                                                'seat_cooler_level': 'body'},
                                        'scopes': ['vehicle_cmds'],
                                        'transport': 'command_proxy',
                                        'requires_confirmation': False,
                                        'description_zh': '设置座椅通风',
                                        'examples_zh': ['把主驾座椅通风设为二档'],
                                        'limitations': ['设置座椅冷却。需要开启 '
                                                        '[预处理](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                        '或气候保持器。'],
                                        'official_description_en': 'Sets seat cooling. Requires '
                                                                   '[preconditioning](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                                   'or climate keeper to be on.',
                                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                        'source_group': 'vehicle-commands',
                                        'user_facing': True,
                                        'enabled': True,
                                        'token_type': 'user',
                                        'success_rule': 'result_true',
                                        'response_format': 'json',
                                        'request_example': {'seat_position': 1, 'seat_cooler_level': 1}},
 'vehicle_remote_seat_heater_request': {'id': 'vehicle_remote_seat_heater_request',
                                        'official_name': 'remote_seat_heater_request',
                                        'method': 'POST',
                                        'path': '/api/1/vehicles/{vin}/command/remote_seat_heater_request',
                                        'category': 'control',
                                        'domain': 'vehicle',
                                        'parameters': {'type': 'object',
                                                       'properties': {'vin': {'type': 'string',
                                                                              'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                             'VIN。'},
                                                                      'seat_position': {'type': 'integer',
                                                                                        'description': '设置加热级别的座位。\n'
                                                                                                       '\n'
                                                                                                       '- 0: 前左\n'
                                                                                                       '\n'
                                                                                                       '- 1: 前右\n'
                                                                                                       '\n'
                                                                                                       '- 2: 后左\n'
                                                                                                       '\n'
                                                                                                       '- 3: '
                                                                                                       '后左靠背\n'
                                                                                                       '\n'
                                                                                                       '- 4: 后中\n'
                                                                                                       '\n'
                                                                                                       '- 5: 后右\n'
                                                                                                       '\n'
                                                                                                       '- 6: '
                                                                                                       '后右靠背\n'
                                                                                                       '\n'
                                                                                                       '- 7: '
                                                                                                       '第三排左侧\n'
                                                                                                       '\n'
                                                                                                       '- 8: '
                                                                                                       '第三排右侧',
                                                                                        'enum': [0,
                                                                                                 1,
                                                                                                 2,
                                                                                                 3,
                                                                                                 4,
                                                                                                 5,
                                                                                                 6,
                                                                                                 7,
                                                                                                 8]},
                                                                      'level': {'type': 'integer',
                                                                                'description': '加热级别。\n'
                                                                                               '\n'
                                                                                               '- 0: 关闭\n'
                                                                                               '\n'
                                                                                               '- 1: 低\n'
                                                                                               '\n'
                                                                                               '- 2: 中\n'
                                                                                               '\n'
                                                                                               '- 3: 高',
                                                                                'enum': [0, 1, 2, 3]}},
                                                       'required': ['level', 'seat_position'],
                                                       'additionalProperties': False},
                                        'parameter_locations': {'vin': 'path',
                                                                'seat_position': 'body',
                                                                'level': 'body'},
                                        'scopes': ['vehicle_cmds'],
                                        'transport': 'command_proxy',
                                        'requires_confirmation': False,
                                        'description_zh': '设置座椅加热',
                                        'examples_zh': ['把主驾座椅加热设为一档'],
                                        'limitations': ['设置座椅加热。需要开启 '
                                                        '[预处理](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                        '或气候保持器。'],
                                        'official_description_en': 'Sets seat heating. Requires '
                                                                   '[preconditioning](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                                   'or climate keeper to be on.',
                                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                        'source_group': 'vehicle-commands',
                                        'user_facing': True,
                                        'enabled': True,
                                        'token_type': 'user',
                                        'success_rule': 'result_true',
                                        'response_format': 'json',
                                        'request_example': {'seat_position': 1, 'level': 1}},
 'vehicle_remote_start_drive': {'id': 'vehicle_remote_start_drive',
                                'official_name': 'remote_start_drive',
                                'method': 'POST',
                                'path': '/api/1/vehicles/{vin}/command/remote_start_drive',
                                'category': 'control',
                                'domain': 'vehicle',
                                'parameters': {'type': 'object',
                                               'properties': {'vin': {'type': 'string',
                                                                      'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                               'required': [],
                                               'additionalProperties': False},
                                'parameter_locations': {'vin': 'path'},
                                'scopes': ['vehicle_cmds'],
                                'transport': 'command_proxy',
                                'requires_confirmation': True,
                                'description_zh': '授权无钥匙驾驶',
                                'examples_zh': ['允许这辆车临时无钥匙驾驶'],
                                'limitations': ['远程启动车辆。需要启用无钥匙驾驶。'],
                                'official_description_en': 'Starts the vehicle remotely. Requires keyless driving '
                                                           'to be enabled.',
                                'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                'source_group': 'vehicle-commands',
                                'user_facing': True,
                                'enabled': True,
                                'token_type': 'user',
                                'success_rule': 'result_true',
                                'response_format': 'json',
                                'request_example': {}},
 'vehicle_remote_steering_wheel_heat_level_request': {'id': 'vehicle_remote_steering_wheel_heat_level_request',
                                                      'official_name': 'remote_steering_wheel_heat_level_request',
                                                      'method': 'POST',
                                                      'path': '/api/1/vehicles/{vin}/command/remote_steering_wheel_heat_level_request',
                                                      'category': 'control',
                                                      'domain': 'vehicle',
                                                      'parameters': {'type': 'object',
                                                                     'properties': {'vin': {'type': 'string',
                                                                                            'description': '车辆 '
                                                                                                           'VIN；省略时使用应用中已配置的 '
                                                                                                           'VIN。'},
                                                                                    'level': {'type': 'integer',
                                                                                              'description': '加热级别。\n'
                                                                                                             '\n'
                                                                                                             '- '
                                                                                                             '0: '
                                                                                                             '关闭\n'
                                                                                                             '\n'
                                                                                                             '- '
                                                                                                             '1: '
                                                                                                             '低\n'
                                                                                                             '\n'
                                                                                                             '- '
                                                                                                             '3: '
                                                                                                             '高',
                                                                                              'enum': [0, 1, 3]}},
                                                                     'required': ['level'],
                                                                     'additionalProperties': False},
                                                      'parameter_locations': {'vin': 'path', 'level': 'body'},
                                                      'scopes': ['vehicle_cmds'],
                                                      'transport': 'command_proxy',
                                                      'requires_confirmation': False,
                                                      'description_zh': '设置方向盘加热等级',
                                                      'examples_zh': ['方向盘加热设为低档'],
                                                      'limitations': ['设置方向盘温度。需要开启 '
                                                                      '[预处理](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                                      '或气候保持器。'],
                                                      'official_description_en': 'Sets steering wheel heat level. '
                                                                                 'Requires '
                                                                                 '[preconditioning](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                                                 'or climate keeper to be on.',
                                                      'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                                      'source_group': 'vehicle-commands',
                                                      'user_facing': True,
                                                      'enabled': True,
                                                      'token_type': 'user',
                                                      'success_rule': 'result_true',
                                                      'response_format': 'json',
                                                      'request_example': {'level': 1}},
 'vehicle_remote_steering_wheel_heater_request': {'id': 'vehicle_remote_steering_wheel_heater_request',
                                                  'official_name': 'remote_steering_wheel_heater_request',
                                                  'method': 'POST',
                                                  'path': '/api/1/vehicles/{vin}/command/remote_steering_wheel_heater_request',
                                                  'category': 'control',
                                                  'domain': 'vehicle',
                                                  'parameters': {'type': 'object',
                                                                 'properties': {'vin': {'type': 'string',
                                                                                        'description': '车辆 '
                                                                                                       'VIN；省略时使用应用中已配置的 '
                                                                                                       'VIN。'},
                                                                                'on': {'type': 'boolean'}},
                                                                 'required': ['on'],
                                                                 'additionalProperties': False},
                                                  'parameter_locations': {'vin': 'path', 'on': 'body'},
                                                  'scopes': ['vehicle_cmds'],
                                                  'transport': 'command_proxy',
                                                  'requires_confirmation': False,
                                                  'description_zh': '切换方向盘加热',
                                                  'examples_zh': ['打开方向盘加热'],
                                                  'limitations': ['设置方向盘加热功能的开/关。适用于不支持自动方向盘加热的车辆。需要开启 '
                                                                  '[预处理](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                                  '或气候保持器。'],
                                                  'official_description_en': 'Sets steering wheel heating on/off. '
                                                                             'For vehicles that do not support '
                                                                             'auto steering wheel heat. Requires '
                                                                             '[preconditioning](/docs/fleet-api/endpoints/vehicle-commands#auto-conditioning-start) '
                                                                             'or climate keeper to be on.',
                                                  'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                                  'source_group': 'vehicle-commands',
                                                  'user_facing': True,
                                                  'enabled': True,
                                                  'token_type': 'user',
                                                  'success_rule': 'result_true',
                                                  'response_format': 'json',
                                                  'request_example': {'on': True}},
 'vehicle_remove_charge_schedule': {'id': 'vehicle_remove_charge_schedule',
                                    'official_name': 'remove_charge_schedule',
                                    'method': 'POST',
                                    'path': '/api/1/vehicles/{vin}/command/remove_charge_schedule',
                                    'category': 'control',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'},
                                                                  'id': {'type': 'integer',
                                                                         'description': '要删除的计划的 ID。'}},
                                                   'required': ['id'],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'path', 'id': 'body'},
                                    'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                                    'transport': 'command_proxy',
                                    'requires_confirmation': False,
                                    'description_zh': '删除指定充电计划',
                                    'examples_zh': ['取消编号一的充电计划'],
                                    'limitations': ['根据 ID 删除收费计划。'],
                                    'official_description_en': 'Remove a charge schedule by ID. To view existing '
                                                               'schedules, call the '
                                                               '[vehicle_data](/docs/fleet-api/endpoints/vehicle-endpoints#vehicle-data) '
                                                               'endpoint and request charge_schedule_data.\n'
                                                               '\n'
                                                               'Related: [add charge '
                                                               'schedule](#add-charge-schedule)',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                    'source_group': 'vehicle-commands',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'user',
                                    'success_rule': 'result_true',
                                    'response_format': 'json',
                                    'request_example': {'id': 123}},
 'vehicle_remove_precondition_schedule': {'id': 'vehicle_remove_precondition_schedule',
                                          'official_name': 'remove_precondition_schedule',
                                          'method': 'POST',
                                          'path': '/api/1/vehicles/{vin}/command/remove_precondition_schedule',
                                          'category': 'control',
                                          'domain': 'vehicle',
                                          'parameters': {'type': 'object',
                                                         'properties': {'vin': {'type': 'string',
                                                                                'description': '车辆 '
                                                                                               'VIN；省略时使用应用中已配置的 '
                                                                                               'VIN。'},
                                                                        'id': {'type': 'integer',
                                                                               'description': '要删除的计划的 ID。'}},
                                                         'required': ['id'],
                                                         'additionalProperties': False},
                                          'parameter_locations': {'vin': 'path', 'id': 'body'},
                                          'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                                          'transport': 'command_proxy',
                                          'requires_confirmation': False,
                                          'description_zh': '删除指定预热计划',
                                          'examples_zh': ['取消编号一的预热计划'],
                                          'limitations': ['根据 ID 删除先决条件计划。'],
                                          'official_description_en': 'Remove a precondition schedule by ID. To '
                                                                     'view existing schedules, call the '
                                                                     '[vehicle_data](/docs/fleet-api/endpoints/vehicle-endpoints#vehicle-data) '
                                                                     'endpoint and request '
                                                                     'preconditioning_schedule_data.\n'
                                                                     '\n'
                                                                     'Related: [add precondition '
                                                                     'schedule](#add-precondition-schedule)',
                                          'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                          'source_group': 'vehicle-commands',
                                          'user_facing': True,
                                          'enabled': True,
                                          'token_type': 'user',
                                          'success_rule': 'result_true',
                                          'response_format': 'json',
                                          'request_example': {'id': 123}},
 'vehicle_reset_pin_to_drive_pin': {'id': 'vehicle_reset_pin_to_drive_pin',
                                    'official_name': 'reset_pin_to_drive_pin',
                                    'method': 'POST',
                                    'path': '/api/1/vehicles/{vin}/command/reset_pin_to_drive_pin',
                                    'category': 'control',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'}},
                                                   'required': [],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'path'},
                                    'scopes': ['vehicle_cmds'],
                                    'transport': 'command_proxy',
                                    'requires_confirmation': False,
                                    'description_zh': '重置驾驶 PIN',
                                    'examples_zh': ['已按要求排除'],
                                    'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                                    '移除驾驶的PIN。 '
                                                    '要求车辆处于“使用pin驾驶”模式而不是“代客泊车”模式。请注意，此命令仅在PIN码未激活时有效。此命令仅适用于车队管理员或所有者。此命令必须使用Tesla车辆命令协议 '
                                                    '- '
                                                    '有关更多信息，请参阅[此文档](/docs/fleet-api/announcements#2023-10-09-rest-api-vehicle-commands-endpoint-deprecation-warning)。'],
                                    'official_description_en': 'Removes PIN to Drive. Requires the car to be in '
                                                               'Pin to Drive mode and not in Valet mode. Note '
                                                               'that this only works if PIN to Drive is not '
                                                               'active. This command is only accessible to fleet '
                                                               'managers or owners. This command also requires '
                                                               'the Tesla Vehicle Command Protocol - for more '
                                                               'information, refer to the documentation '
                                                               '[here](/docs/fleet-api/announcements#2023-10-09-rest-api-vehicle-commands-endpoint-deprecation-warning).',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                    'source_group': 'vehicle-commands',
                                    'user_facing': False,
                                    'enabled': False,
                                    'token_type': 'user',
                                    'success_rule': 'result_true',
                                    'response_format': 'json',
                                    'excluded_reason': 'user_explicitly_excluded',
                                    'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                                    'request_example': {}},
 'vehicle_reset_valet_pin': {'id': 'vehicle_reset_valet_pin',
                             'official_name': 'reset_valet_pin',
                             'method': 'POST',
                             'path': '/api/1/vehicles/{vin}/command/reset_valet_pin',
                             'category': 'control',
                             'domain': 'vehicle',
                             'parameters': {'type': 'object',
                                            'properties': {'vin': {'type': 'string',
                                                                   'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                            'required': [],
                                            'additionalProperties': False},
                             'parameter_locations': {'vin': 'path'},
                             'scopes': ['vehicle_cmds'],
                             'transport': 'command_proxy',
                             'requires_confirmation': False,
                             'description_zh': '重置代客泊车 PIN',
                             'examples_zh': ['已按要求排除'],
                             'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                             '删除代客模式的PIN。要使用此命令，必须禁用代客模式。 请参阅 '
                                             '[set_valet_mode](/docs/fleet-api/endpoints/vehicle-commands#set-valet-mode)。'],
                             'official_description_en': 'Removes PIN for Valet Mode. To use this command, valet '
                                                        'mode must be disabled. See '
                                                        '[set_valet_mode](/docs/fleet-api/endpoints/vehicle-commands#set-valet-mode).',
                             'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                             'source_group': 'vehicle-commands',
                             'user_facing': False,
                             'enabled': False,
                             'token_type': 'user',
                             'success_rule': 'result_true',
                             'response_format': 'json',
                             'excluded_reason': 'user_explicitly_excluded',
                             'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                             'request_example': {}},
 'vehicle_schedule_software_update': {'id': 'vehicle_schedule_software_update',
                                      'official_name': 'schedule_software_update',
                                      'method': 'POST',
                                      'path': '/api/1/vehicles/{vin}/command/schedule_software_update',
                                      'category': 'control',
                                      'domain': 'vehicle',
                                      'parameters': {'type': 'object',
                                                     'properties': {'vin': {'type': 'string',
                                                                            'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                           'VIN。'},
                                                                    'offset_sec': {'type': 'integer'}},
                                                     'required': ['offset_sec'],
                                                     'additionalProperties': False},
                                      'parameter_locations': {'vin': 'path', 'offset_sec': 'body'},
                                      'scopes': ['vehicle_cmds'],
                                      'transport': 'command_proxy',
                                      'requires_confirmation': True,
                                      'description_zh': '安排软件更新',
                                      'examples_zh': ['十分钟后安装车辆软件更新'],
                                      'limitations': ['安排将来安装的车辆软件更新的时间（无线“OTA”）。'],
                                      'official_description_en': 'Schedules a vehicle software update (over the '
                                                                 'air "OTA") to be installed in the future.',
                                      'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                      'source_group': 'vehicle-commands',
                                      'user_facing': True,
                                      'enabled': True,
                                      'token_type': 'user',
                                      'success_rule': 'result_true',
                                      'response_format': 'json',
                                      'request_example': {'offset_sec': 69}},
 'vehicle_set_bioweapon_mode': {'id': 'vehicle_set_bioweapon_mode',
                                'official_name': 'set_bioweapon_mode',
                                'method': 'POST',
                                'path': '/api/1/vehicles/{vin}/command/set_bioweapon_mode',
                                'category': 'control',
                                'domain': 'vehicle',
                                'parameters': {'type': 'object',
                                               'properties': {'vin': {'type': 'string',
                                                                      'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                              'on': {'type': 'boolean'},
                                                              'manual_override': {'type': 'boolean'}},
                                               'required': ['manual_override', 'on'],
                                               'additionalProperties': False},
                                'parameter_locations': {'vin': 'path', 'on': 'body', 'manual_override': 'body'},
                                'scopes': ['vehicle_cmds'],
                                'transport': 'command_proxy',
                                'requires_confirmation': False,
                                'description_zh': '切换生物武器防御模式',
                                'examples_zh': ['开启生物武器防御模式'],
                                'limitations': ['打开和关闭生物武器防御模式。'],
                                'official_description_en': 'Turns Bioweapon Defense Mode on and off.',
                                'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                'source_group': 'vehicle-commands',
                                'user_facing': True,
                                'enabled': True,
                                'token_type': 'user',
                                'success_rule': 'result_true',
                                'response_format': 'json',
                                'request_example': {'on': True, 'manual_override': True}},
 'vehicle_set_cabin_overheat_protection': {'id': 'vehicle_set_cabin_overheat_protection',
                                           'official_name': 'set_cabin_overheat_protection',
                                           'method': 'POST',
                                           'path': '/api/1/vehicles/{vin}/command/set_cabin_overheat_protection',
                                           'category': 'control',
                                           'domain': 'vehicle',
                                           'parameters': {'type': 'object',
                                                          'properties': {'vin': {'type': 'string',
                                                                                 'description': '车辆 '
                                                                                                'VIN；省略时使用应用中已配置的 '
                                                                                                'VIN。'},
                                                                         'on': {'type': 'boolean'},
                                                                         'fan_only': {'type': 'boolean'}},
                                                          'required': ['fan_only', 'on'],
                                                          'additionalProperties': False},
                                           'parameter_locations': {'vin': 'path',
                                                                   'on': 'body',
                                                                   'fan_only': 'body'},
                                           'scopes': ['vehicle_cmds'],
                                           'transport': 'command_proxy',
                                           'requires_confirmation': False,
                                           'description_zh': '设置驾驶室过热保护',
                                           'examples_zh': ['开启驾驶室过热保护并使用空调'],
                                           'limitations': ['设置车辆过热保护。'],
                                           'official_description_en': 'Sets the vehicle overheat protection.',
                                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                           'source_group': 'vehicle-commands',
                                           'user_facing': True,
                                           'enabled': True,
                                           'token_type': 'user',
                                           'success_rule': 'result_true',
                                           'response_format': 'json',
                                           'request_example': {'on': True, 'fan_only': True}},
 'vehicle_set_charge_limit': {'id': 'vehicle_set_charge_limit',
                              'official_name': 'set_charge_limit',
                              'method': 'POST',
                              'path': '/api/1/vehicles/{vin}/command/set_charge_limit',
                              'category': 'control',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                            'percent': {'type': 'integer',
                                                                        'description': '代表电池百分比的整数，达到该百分比时将停止充电。最小 '
                                                                                       '50，最大 100。注意：无效百分比将返回成功响应',
                                                                        'minimum': 50,
                                                                        'maximum': 100}},
                                             'required': ['percent'],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'path', 'percent': 'body'},
                              'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                              'transport': 'command_proxy',
                              'requires_confirmation': False,
                              'description_zh': '设置充电上限',
                              'examples_zh': ['把充电上限设为百分之八十'],
                              'limitations': ['设置车辆充电限额。This command will return already_set if the requested '
                                              'percent is the same as the existing charge limit.'],
                              'official_description_en': 'Sets the vehicle charge limit. This command will return '
                                                         'already_set if the requested percent is the same as the '
                                                         'existing charge limit.',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                              'source_group': 'vehicle-commands',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'result_true',
                              'response_format': 'json',
                              'request_example': {'percent': 69}},
 'vehicle_set_charging_amps': {'id': 'vehicle_set_charging_amps',
                               'official_name': 'set_charging_amps',
                               'method': 'POST',
                               'path': '/api/1/vehicles/{vin}/command/set_charging_amps',
                               'category': 'control',
                               'domain': 'vehicle',
                               'parameters': {'type': 'object',
                                              'properties': {'vin': {'type': 'string',
                                                                     'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                             'charging_amps': {'type': 'integer'}},
                                              'required': ['charging_amps'],
                                              'additionalProperties': False},
                               'parameter_locations': {'vin': 'path', 'charging_amps': 'body'},
                               'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                               'transport': 'command_proxy',
                               'requires_confirmation': False,
                               'description_zh': '设置充电电流',
                               'examples_zh': ['充电电流设为十六安'],
                               'limitations': ['设置车辆充电电流。'],
                               'official_description_en': 'Sets the vehicle charging amps.',
                               'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                               'source_group': 'vehicle-commands',
                               'user_facing': True,
                               'enabled': True,
                               'token_type': 'user',
                               'success_rule': 'result_true',
                               'response_format': 'json',
                               'request_example': {'charging_amps': 32}},
 'vehicle_set_climate_keeper_mode': {'id': 'vehicle_set_climate_keeper_mode',
                                     'official_name': 'set_climate_keeper_mode',
                                     'method': 'POST',
                                     'path': '/api/1/vehicles/{vin}/command/set_climate_keeper_mode',
                                     'category': 'control',
                                     'domain': 'vehicle',
                                     'parameters': {'type': 'object',
                                                    'properties': {'vin': {'type': 'string',
                                                                           'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                          'VIN。'},
                                                                   'climate_keeper_mode': {'type': 'integer',
                                                                                           'enum': [0, 1, 2, 3]}},
                                                    'required': ['climate_keeper_mode'],
                                                    'additionalProperties': False},
                                     'parameter_locations': {'vin': 'path', 'climate_keeper_mode': 'body'},
                                     'scopes': ['vehicle_cmds'],
                                     'transport': 'command_proxy',
                                     'requires_confirmation': False,
                                     'description_zh': '设置空调保持模式',
                                     'examples_zh': ['开启露营模式'],
                                     'limitations': ['启用温度保持模式。可设置的值为 0，1，2，3。分别对应 “关闭”， “保持模式”， “宠物模式”，“露营模式”'],
                                     'official_description_en': 'Enables climate keeper mode. Accepted values '
                                                                'are: 0,1,2,3. Mapping to respectively Off, Keep '
                                                                'Mode, Dog Mode, Camp Mode.',
                                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                     'source_group': 'vehicle-commands',
                                     'user_facing': True,
                                     'enabled': True,
                                     'token_type': 'user',
                                     'success_rule': 'result_true',
                                     'response_format': 'json',
                                     'request_example': {'climate_keeper_mode': 0}},
 'vehicle_set_cop_temp': {'id': 'vehicle_set_cop_temp',
                          'official_name': 'set_cop_temp',
                          'method': 'POST',
                          'path': '/api/1/vehicles/{vin}/command/set_cop_temp',
                          'category': 'control',
                          'domain': 'vehicle',
                          'parameters': {'type': 'object',
                                         'properties': {'vin': {'type': 'string',
                                                                'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                        'cop_temp': {'type': 'integer', 'enum': [0, 1, 2]}},
                                         'required': ['cop_temp'],
                                         'additionalProperties': False},
                          'parameter_locations': {'vin': 'path', 'cop_temp': 'body'},
                          'scopes': ['vehicle_cmds'],
                          'transport': 'command_proxy',
                          'requires_confirmation': False,
                          'description_zh': '设置过热保护温度等级',
                          'examples_zh': ['过热保护温度设为中档'],
                          'limitations': ['调节驾驶室过热保护温度(COP)。该命令不会激活COP。精确的目标温度取决于用户是否选择了C或F。可接受的值为：“0”、“1”、“2”。分别映射到低(90F/30C)、中(95F/35C)、高(100F/40C)。'],
                          'official_description_en': 'Adjusts the Cabin Overheat Protection temperature (COP). '
                                                     'This command will not activate COP. The precise target '
                                                     'temperature depends on if the user has selected C or F. '
                                                     'Accepted values are: 0,1,2. Mapping to respectively Low '
                                                     '(90F/30C), Medium (95F/35C), High (100F/40C).',
                          'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                          'source_group': 'vehicle-commands',
                          'user_facing': True,
                          'enabled': True,
                          'token_type': 'user',
                          'success_rule': 'result_true',
                          'response_format': 'json',
                          'request_example': {'cop_temp': 1}},
 'vehicle_set_pin_to_drive': {'id': 'vehicle_set_pin_to_drive',
                              'official_name': 'set_pin_to_drive',
                              'method': 'POST',
                              'path': '/api/1/vehicles/{vin}/command/set_pin_to_drive',
                              'category': 'control',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                            'on': {'type': 'boolean'},
                                                            'password': {'type': 'string'}},
                                             'required': ['on', 'password'],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'path', 'on': 'body', 'password': 'body'},
                              'scopes': ['vehicle_cmds'],
                              'transport': 'command_proxy',
                              'requires_confirmation': False,
                              'description_zh': '设置驾驶 PIN',
                              'examples_zh': ['已按要求排除'],
                              'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                              '设置四位数的驾驶PIN。必须先输入该PIN码，然后才能驾驶车辆。设置PIN码后，即使禁用PIN码驾驶，车辆也会记住其值，并且会丢弃使用此方法提供的任何新PIN码。要更改现有PIN，请首先调用Reset_pin_to_drive_pin。此命令必须使用Tesla车辆命令协议 '
                                              '- '
                                              '有关更多信息，请参阅[此文档](/docs/fleet-api/announcements#2023-10-09-rest-api-vehicle-commands-endpoint-deprecation-warning)。'],
                              'official_description_en': 'Sets a four-digit passcode for PIN to Drive. This PIN '
                                                         'must then be entered before the vehicle can be driven. '
                                                         'Once a PIN is set, the vehicle remembers its value even '
                                                         'when PIN to Drive is disabled and it will discard any '
                                                         'new PIN provided using this method. To change an '
                                                         'existing PIN, first call reset_pin_to_drive_pin. This '
                                                         'command is only accessible to fleet managers or owners. '
                                                         'This command also requires the Tesla Vehicle Command '
                                                         'Protocol - for more information, refer to the '
                                                         'documentation '
                                                         '[here](/docs/fleet-api/announcements#2023-10-09-rest-api-vehicle-commands-endpoint-deprecation-warning).',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                              'source_group': 'vehicle-commands',
                              'user_facing': False,
                              'enabled': False,
                              'token_type': 'user',
                              'success_rule': 'result_true',
                              'response_format': 'json',
                              'excluded_reason': 'user_explicitly_excluded',
                              'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                              'request_example': {'on': True, 'password': '1234'}},
 'vehicle_set_preconditioning_max': {'id': 'vehicle_set_preconditioning_max',
                                     'official_name': 'set_preconditioning_max',
                                     'method': 'POST',
                                     'path': '/api/1/vehicles/{vin}/command/set_preconditioning_max',
                                     'category': 'control',
                                     'domain': 'vehicle',
                                     'parameters': {'type': 'object',
                                                    'properties': {'vin': {'type': 'string',
                                                                           'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                          'VIN。'},
                                                                   'on': {'type': 'boolean'},
                                                                   'manual_override': {'type': 'boolean'}},
                                                    'required': ['manual_override', 'on'],
                                                    'additionalProperties': False},
                                     'parameter_locations': {'vin': 'path',
                                                             'on': 'body',
                                                             'manual_override': 'body'},
                                     'scopes': ['vehicle_cmds'],
                                     'transport': 'command_proxy',
                                     'requires_confirmation': False,
                                     'description_zh': '切换最大预热或除霜',
                                     'examples_zh': ['开启最大除霜'],
                                     'limitations': ['设置空调预处理的覆盖 - 如果不使用覆盖，则它应默认为空。'],
                                     'official_description_en': 'Sets an override for preconditioning — it should '
                                                                'default to empty if no override is used.',
                                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                     'source_group': 'vehicle-commands',
                                     'user_facing': True,
                                     'enabled': True,
                                     'token_type': 'user',
                                     'success_rule': 'result_true',
                                     'response_format': 'json',
                                     'request_example': {'on': True, 'manual_override': True}},
 'vehicle_set_scheduled_charging': {'id': 'vehicle_set_scheduled_charging',
                                    'official_name': 'set_scheduled_charging',
                                    'method': 'POST',
                                    'path': '/api/1/vehicles/{vin}/command/set_scheduled_charging',
                                    'category': 'control',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'},
                                                                  'enable': {'type': 'boolean'},
                                                                  'time': {'type': 'integer',
                                                                           'minimum': 0,
                                                                           'maximum': 1439}},
                                                   'required': ['enable', 'time'],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'path', 'enable': 'body', 'time': 'body'},
                                    'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                                    'transport': 'command_proxy',
                                    'requires_confirmation': False,
                                    'description_zh': '设置旧版预约充电',
                                    'examples_zh': ['每天凌晨一点开始充电'],
                                    'limitations': ['从固件版本 2024.26 开始，不建议使用此端点。应改用 [add charge '
                                                    'schedule](#add-charge-schedule) 命令。\n'
                                                    '\n'
                                                    '设置充电完成的时间。 time参数是0:00过后的分钟（例如：time=120 计划在车辆当地时间凌晨 2:00 '
                                                    '充电）'],
                                    'official_description_en': 'This endpoint is not recommended beginning with '
                                                               'firmware version 2024.26. The [add charge '
                                                               'schedule](#add-charge-schedule) command should be '
                                                               'used instead.\n'
                                                               '\n'
                                                               'Sets a time at which charging should be '
                                                               'completed. The time parameter is minutes after '
                                                               'midnight (e.g: time=120 schedules charging for '
                                                               '2:00am vehicle local time).',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                    'source_group': 'vehicle-commands',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'user',
                                    'success_rule': 'result_true',
                                    'response_format': 'json',
                                    'request_example': {'enable': True, 'time': 120}},
 'vehicle_set_scheduled_departure': {'id': 'vehicle_set_scheduled_departure',
                                     'official_name': 'set_scheduled_departure',
                                     'method': 'POST',
                                     'path': '/api/1/vehicles/{vin}/command/set_scheduled_departure',
                                     'category': 'control',
                                     'domain': 'vehicle',
                                     'parameters': {'type': 'object',
                                                    'properties': {'vin': {'type': 'string',
                                                                           'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                          'VIN。'},
                                                                   'enable': {'type': 'boolean'},
                                                                   'departure_time': {'type': 'integer',
                                                                                      'minimum': 0,
                                                                                      'maximum': 1439},
                                                                   'off_peak_charging_enabled': {'type': 'boolean'},
                                                                   'off_peak_charging_weekdays_only': {'type': 'boolean'},
                                                                   'preconditioning_enabled': {'type': 'boolean'},
                                                                   'end_off_peak_time': {'type': 'integer',
                                                                                         'minimum': 0,
                                                                                         'maximum': 1439}},
                                                    'required': ['departure_time', 'enable'],
                                                    'additionalProperties': False},
                                     'parameter_locations': {'vin': 'path',
                                                             'enable': 'body',
                                                             'departure_time': 'body',
                                                             'off_peak_charging_enabled': 'body',
                                                             'off_peak_charging_weekdays_only': 'body',
                                                             'preconditioning_enabled': 'body',
                                                             'end_off_peak_time': 'body'},
                                     'scopes': ['vehicle_cmds', 'vehicle_charging_cmds'],
                                     'transport': 'command_proxy',
                                     'requires_confirmation': False,
                                     'description_zh': '设置旧版预约出发',
                                     'examples_zh': ['工作日早上八点准备出发'],
                                     'limitations': ['从固件版本 2024.26 开始，不建议使用此端点。应改用 [add precondition '
                                                     'schedule](#add-precondition-schedule) 命令。\n'
                                                     '\n'
                                                     '设置完成出发的时间。 departure_time 和 end_off_peak_time '
                                                     '参数是午夜后的分钟数（例如：departure_time=120 安排车辆当地时间凌晨 2:00 出发）。'],
                                     'official_description_en': 'This endpoint is not recommended beginning with '
                                                                'firmware version 2024.26. The [add precondition '
                                                                'schedule](#add-precondition-schedule) command '
                                                                'should be used instead.\n'
                                                                '\n'
                                                                'Sets a time at which departure should be '
                                                                'completed. The departure_time and '
                                                                'end_off_peak_time parameters are minutes after '
                                                                'midnight (e.g: departure_time=120 schedules '
                                                                'departure for 2:00am vehicle local time).',
                                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                     'source_group': 'vehicle-commands',
                                     'user_facing': True,
                                     'enabled': True,
                                     'token_type': 'user',
                                     'success_rule': 'result_true',
                                     'response_format': 'json',
                                     'request_example': {'enable': True,
                                                         'departure_time': 120,
                                                         'off_peak_charging_enabled': False,
                                                         'off_peak_charging_weekdays_only': True,
                                                         'preconditioning_enabled': True,
                                                         'end_off_peak_time': 120}},
 'vehicle_set_sentry_mode': {'id': 'vehicle_set_sentry_mode',
                             'official_name': 'set_sentry_mode',
                             'method': 'POST',
                             'path': '/api/1/vehicles/{vin}/command/set_sentry_mode',
                             'category': 'control',
                             'domain': 'vehicle',
                             'parameters': {'type': 'object',
                                            'properties': {'vin': {'type': 'string',
                                                                   'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                           'on': {'type': 'boolean'}},
                                            'required': ['on'],
                                            'additionalProperties': False},
                             'parameter_locations': {'vin': 'path', 'on': 'body'},
                             'scopes': ['vehicle_cmds'],
                             'transport': 'command_proxy',
                             'requires_confirmation': False,
                             'description_zh': '切换哨兵模式',
                             'examples_zh': ['开启哨兵模式'],
                             'limitations': ['启用和禁用哨兵模式。'],
                             'official_description_en': 'Enables and disables Sentry Mode. Sentry Mode allows '
                                                        'customers to watch the vehicle cameras live from the '
                                                        'mobile app, as well as record sentry events.',
                             'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                             'source_group': 'vehicle-commands',
                             'user_facing': True,
                             'enabled': True,
                             'token_type': 'user',
                             'success_rule': 'result_true',
                             'response_format': 'json',
                             'request_example': {'on': True}},
 'vehicle_set_temps': {'id': 'vehicle_set_temps',
                       'official_name': 'set_temps',
                       'method': 'POST',
                       'path': '/api/1/vehicles/{vin}/command/set_temps',
                       'category': 'control',
                       'domain': 'vehicle',
                       'parameters': {'type': 'object',
                                      'properties': {'vin': {'type': 'string',
                                                             'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                     'driver_temp': {'type': 'number', 'description': '温度，单位摄氏度。'},
                                                     'passenger_temp': {'type': 'number',
                                                                        'description': '温度，单位摄氏度。'}},
                                      'required': ['driver_temp', 'passenger_temp'],
                                      'additionalProperties': False},
                       'parameter_locations': {'vin': 'path', 'driver_temp': 'body', 'passenger_temp': 'body'},
                       'scopes': ['vehicle_cmds'],
                       'transport': 'command_proxy',
                       'requires_confirmation': False,
                       'description_zh': '设置车内温度',
                       'examples_zh': ['把主驾和副驾空调都设为二十二度'],
                       'limitations': ['设置驾驶员侧和/或乘客侧车厢温度（如果启用同步，则设置其他区域）。'],
                       'official_description_en': 'Sets the driver and/or passenger-side cabin temperature (and '
                                                  'other zones if sync is enabled).',
                       'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                       'source_group': 'vehicle-commands',
                       'user_facing': True,
                       'enabled': True,
                       'token_type': 'user',
                       'success_rule': 'result_true',
                       'response_format': 'json',
                       'request_example': {'driver_temp': 70, 'passenger_temp': 70}},
 'vehicle_set_valet_mode': {'id': 'vehicle_set_valet_mode',
                            'official_name': 'set_valet_mode',
                            'method': 'POST',
                            'path': '/api/1/vehicles/{vin}/command/set_valet_mode',
                            'category': 'control',
                            'domain': 'vehicle',
                            'parameters': {'type': 'object',
                                           'properties': {'vin': {'type': 'string',
                                                                  'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                          'on': {'type': 'boolean'},
                                                          'password': {'type': 'string'}},
                                           'required': ['on', 'password'],
                                           'additionalProperties': False},
                            'parameter_locations': {'vin': 'path', 'on': 'body', 'password': 'body'},
                            'scopes': ['vehicle_cmds'],
                            'transport': 'command_proxy',
                            'requires_confirmation': False,
                            'description_zh': '设置代客泊车模式及 PIN',
                            'examples_zh': ['已按要求排除'],
                            'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                            '打开代客模式并设置一个四位数的密码，然后必须输入该密码才能禁用代客模式。'],
                            'official_description_en': 'Turns on Valet Mode and sets a four-digit passcode that '
                                                       'must then be entered to disable Valet Mode.',
                            'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                            'source_group': 'vehicle-commands',
                            'user_facing': False,
                            'enabled': False,
                            'token_type': 'user',
                            'success_rule': 'result_true',
                            'response_format': 'json',
                            'excluded_reason': 'user_explicitly_excluded',
                            'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                            'request_example': {'on': True, 'password': '1234'}},
 'vehicle_set_vehicle_name': {'id': 'vehicle_set_vehicle_name',
                              'official_name': 'set_vehicle_name',
                              'method': 'POST',
                              'path': '/api/1/vehicles/{vin}/command/set_vehicle_name',
                              'category': 'control',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                            'vehicle_name': {'type': 'string'}},
                                             'required': ['vehicle_name'],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'path', 'vehicle_name': 'body'},
                              'scopes': ['vehicle_cmds'],
                              'transport': 'command_proxy',
                              'requires_confirmation': False,
                              'description_zh': '修改车辆名称',
                              'examples_zh': ['把车辆名称改成小蓝'],
                              'limitations': ['更改车辆的名称。不支持访客模式。此命令必须使用Tesla车辆命令协议 - '
                                              '有关更多信息，请参阅[此文档](/docs/fleet-api/announcements#2023-10-09-rest-api-vehicle-commands-endpoint-deprecation-warning)。'],
                              'official_description_en': 'Changes the name of a vehicle. Not supported in guest '
                                                         'mode. This command also requires the Tesla Vehicle '
                                                         'Command Protocol - for more information, refer to the '
                                                         'documentation '
                                                         '[here](/docs/fleet-api/announcements#2023-10-09-rest-api-vehicle-commands-endpoint-deprecation-warning).',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                              'source_group': 'vehicle-commands',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'result_true',
                              'response_format': 'json',
                              'request_example': {'vehicle_name': 'Cybercar'}},
 'vehicle_speed_limit_activate': {'id': 'vehicle_speed_limit_activate',
                                  'official_name': 'speed_limit_activate',
                                  'method': 'POST',
                                  'path': '/api/1/vehicles/{vin}/command/speed_limit_activate',
                                  'category': 'control',
                                  'domain': 'vehicle',
                                  'parameters': {'type': 'object',
                                                 'properties': {'vin': {'type': 'string',
                                                                        'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                                'pin': {'type': 'string'}},
                                                 'required': ['pin'],
                                                 'additionalProperties': False},
                                  'parameter_locations': {'vin': 'path', 'pin': 'body'},
                                  'scopes': ['vehicle_cmds'],
                                  'transport': 'command_proxy',
                                  'requires_confirmation': False,
                                  'description_zh': '启用限速模式并建立 PIN',
                                  'examples_zh': ['已按要求排除'],
                                  'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                                  '使用四位PIN码激活限速模式。'],
                                  'official_description_en': 'Activates Speed Limit Mode with a four-digit PIN.',
                                  'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                  'source_group': 'vehicle-commands',
                                  'user_facing': False,
                                  'enabled': False,
                                  'token_type': 'user',
                                  'success_rule': 'result_true',
                                  'response_format': 'json',
                                  'excluded_reason': 'user_explicitly_excluded',
                                  'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                                  'request_example': {'pin': '1234'}},
 'vehicle_speed_limit_clear_pin': {'id': 'vehicle_speed_limit_clear_pin',
                                   'official_name': 'speed_limit_clear_pin',
                                   'method': 'POST',
                                   'path': '/api/1/vehicles/{vin}/command/speed_limit_clear_pin',
                                   'category': 'control',
                                   'domain': 'vehicle',
                                   'parameters': {'type': 'object',
                                                  'properties': {'vin': {'type': 'string',
                                                                         'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                        'VIN。'},
                                                                 'pin': {'type': 'string'}},
                                                  'required': ['pin'],
                                                  'additionalProperties': False},
                                   'parameter_locations': {'vin': 'path', 'pin': 'body'},
                                   'scopes': ['vehicle_cmds'],
                                   'transport': 'command_proxy',
                                   'requires_confirmation': False,
                                   'description_zh': '清除限速 PIN',
                                   'examples_zh': ['已按要求排除'],
                                   'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                                   '停用速度限制模式并重置关联的PIN。'],
                                   'official_description_en': 'Deactivates Speed Limit Mode and resets the '
                                                              'associated PIN.',
                                   'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                   'source_group': 'vehicle-commands',
                                   'user_facing': False,
                                   'enabled': False,
                                   'token_type': 'user',
                                   'success_rule': 'result_true',
                                   'response_format': 'json',
                                   'excluded_reason': 'user_explicitly_excluded',
                                   'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                                   'request_example': {'pin': '1234'}},
 'vehicle_speed_limit_clear_pin_admin': {'id': 'vehicle_speed_limit_clear_pin_admin',
                                         'official_name': 'speed_limit_clear_pin_admin',
                                         'method': 'POST',
                                         'path': '/api/1/vehicles/{vin}/command/speed_limit_clear_pin_admin',
                                         'category': 'control',
                                         'domain': 'vehicle',
                                         'parameters': {'type': 'object',
                                                        'properties': {'vin': {'type': 'string',
                                                                               'description': '车辆 '
                                                                                              'VIN；省略时使用应用中已配置的 '
                                                                                              'VIN。'}},
                                                        'required': [],
                                                        'additionalProperties': False},
                                         'parameter_locations': {'vin': 'path'},
                                         'scopes': ['vehicle_cmds'],
                                         'transport': 'command_proxy',
                                         'requires_confirmation': False,
                                         'description_zh': '管理员清除限速 PIN',
                                         'examples_zh': ['已按要求排除'],
                                         'limitations': ['用户明确排除删除用户数据，以及创建、修改、重置或清除 PIN；未接入 Live，不可执行。',
                                                         '停用限速模式并重置相关PIN， 车辆运行固件版本需高于2023.38+。此命令仅适用于车队管理员或所有者。'],
                                         'official_description_en': 'Deactivates Speed Limit Mode and resets the '
                                                                    'associated PIN for vehicles running firmware '
                                                                    'versions 2023.38+. This command is only '
                                                                    'accessible to fleet managers or owners.',
                                         'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                         'source_group': 'vehicle-commands',
                                         'user_facing': False,
                                         'enabled': False,
                                         'token_type': 'user',
                                         'success_rule': 'result_true',
                                         'response_format': 'json',
                                         'excluded_reason': 'user_explicitly_excluded',
                                         'disabled_reason': '用户明确禁止删除用户数据，以及创建、修改、重置或清除 PIN。',
                                         'request_example': {}},
 'vehicle_speed_limit_deactivate': {'id': 'vehicle_speed_limit_deactivate',
                                    'official_name': 'speed_limit_deactivate',
                                    'method': 'POST',
                                    'path': '/api/1/vehicles/{vin}/command/speed_limit_deactivate',
                                    'category': 'control',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'},
                                                                  'pin': {'type': 'string',
                                                                          'pattern': '^[0-9]{4}$'}},
                                                   'required': ['pin'],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'path', 'pin': 'body'},
                                    'scopes': ['vehicle_cmds'],
                                    'transport': 'command_proxy',
                                    'requires_confirmation': True,
                                    'description_zh': '关闭限速模式',
                                    'examples_zh': ['验证我提供的现有 PIN 后关闭限速模式'],
                                    'limitations': ['停用限速模式。'],
                                    'official_description_en': 'Deactivates Speed Limit Mode.',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                    'source_group': 'vehicle-commands',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'user',
                                    'success_rule': 'result_true',
                                    'response_format': 'json',
                                    'request_example': {'pin': '0000'}},
 'vehicle_speed_limit_set_limit': {'id': 'vehicle_speed_limit_set_limit',
                                   'official_name': 'speed_limit_set_limit',
                                   'method': 'POST',
                                   'path': '/api/1/vehicles/{vin}/command/speed_limit_set_limit',
                                   'category': 'control',
                                   'domain': 'vehicle',
                                   'parameters': {'type': 'object',
                                                  'properties': {'vin': {'type': 'string',
                                                                         'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                        'VIN。'},
                                                                 'limit_mph': {'type': 'integer'}},
                                                  'required': ['limit_mph'],
                                                  'additionalProperties': False},
                                   'parameter_locations': {'vin': 'path', 'limit_mph': 'body'},
                                   'scopes': ['vehicle_cmds'],
                                   'transport': 'command_proxy',
                                   'requires_confirmation': True,
                                   'description_zh': '设置限速值',
                                   'examples_zh': ['把限速值设为每小时六十英里'],
                                   'limitations': ['设置速度限制模式的最大速度（以英里/小时为单位）。'],
                                   'official_description_en': 'Sets the maximum speed (in miles per hours) for '
                                                              'Speed Limit Mode.',
                                   'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                   'source_group': 'vehicle-commands',
                                   'user_facing': True,
                                   'enabled': True,
                                   'token_type': 'user',
                                   'success_rule': 'result_true',
                                   'response_format': 'json',
                                   'request_example': {'limit_mph': 69}},
 'vehicle_sun_roof_control': {'id': 'vehicle_sun_roof_control',
                              'official_name': 'sun_roof_control',
                              'method': 'POST',
                              'path': '/api/1/vehicles/{vin}/command/sun_roof_control',
                              'category': 'control',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                            'state': {'type': 'string',
                                                                      'enum': ['stop', 'close', 'vent']}},
                                             'required': ['state'],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'path', 'state': 'body'},
                              'scopes': ['vehicle_cmds'],
                              'transport': 'command_proxy',
                              'requires_confirmation': True,
                              'description_zh': '控制天窗',
                              'examples_zh': ['把天窗开到通风位置'],
                              'limitations': ['控制具有天窗功能的车辆上的天窗。\n'
                                              '\n'
                                              '支持的状态：停止、关闭和通风。Control the sunroof on sunroof-enabled vehicles.\n'
                                              '\n'
                                              'Supported states: stop, close, and vent.'],
                              'official_description_en': 'Control the sunroof on sunroof-enabled vehicles.\n'
                                                         '\n'
                                                         'Supported states: stop, close, and vent.',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                              'source_group': 'vehicle-commands',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'result_true',
                              'response_format': 'json',
                              'request_example': {'state': 'close'}},
 'vehicle_trigger_homelink': {'id': 'vehicle_trigger_homelink',
                              'official_name': 'trigger_homelink',
                              'method': 'POST',
                              'path': '/api/1/vehicles/{vin}/command/trigger_homelink',
                              'category': 'control',
                              'domain': 'vehicle',
                              'parameters': {'type': 'object',
                                             'properties': {'vin': {'type': 'string',
                                                                    'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                            'lat': {'type': 'number',
                                                                    'minimum': -90,
                                                                    'maximum': 90},
                                                            'lon': {'type': 'number',
                                                                    'minimum': -180,
                                                                    'maximum': 180},
                                                            'token': {'type': 'string'}},
                                             'required': ['lat', 'lon', 'token'],
                                             'additionalProperties': False},
                              'parameter_locations': {'vin': 'path',
                                                      'lat': 'body',
                                                      'lon': 'body',
                                                      'token': 'body'},
                              'scopes': ['vehicle_cmds'],
                              'transport': 'command_proxy',
                              'requires_confirmation': True,
                              'description_zh': '触发 HomeLink 车库门',
                              'examples_zh': ['打开已配对的车库门'],
                              'limitations': ['打开HomeLink（用于打开和关闭车库门）。如果车辆未配备HomeLink，此命令将返回错误 not_supported。'],
                              'official_description_en': 'Turns on HomeLink (used to open and close garage '
                                                         'doors). This command will error with not_supported if '
                                                         'the vehicle is not equipped for HomeLink.',
                              'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                              'source_group': 'vehicle-commands',
                              'user_facing': True,
                              'enabled': True,
                              'token_type': 'user',
                              'success_rule': 'result_true',
                              'response_format': 'json',
                              'request_example': {'lat': 45, 'lon': 45, 'token': 'TOKEN'}},
 'vehicle_upcoming_calendar_entries': {'id': 'vehicle_upcoming_calendar_entries',
                                       'official_name': 'upcoming_calendar_entries',
                                       'method': 'POST',
                                       'path': '/api/1/vehicles/{vin}/command/upcoming_calendar_entries',
                                       'category': 'control',
                                       'domain': 'vehicle',
                                       'parameters': {'type': 'object',
                                                      'properties': {'vin': {'type': 'string',
                                                                             'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                            'VIN。'},
                                                                     'calendar_data': {'type': 'string'}},
                                                      'required': ['calendar_data'],
                                                      'additionalProperties': False},
                                       'parameter_locations': {'vin': 'path', 'calendar_data': 'body'},
                                       'scopes': ['vehicle_cmds'],
                                       'transport': 'command_proxy',
                                       'requires_confirmation': False,
                                       'description_zh': '同步即将到来的日程',
                                       'examples_zh': ['把我选中的日程同步到车机'],
                                       'limitations': ['即将到来的日历条目存储在车辆上。'],
                                       'official_description_en': 'Upcoming calendar entries stored on the '
                                                                  'vehicle.',
                                       'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                                       'source_group': 'vehicle-commands',
                                       'user_facing': True,
                                       'enabled': True,
                                       'token_type': 'user',
                                       'success_rule': 'result_true',
                                       'response_format': 'json',
                                       'request_example': {'calendar_data': '{"calendar_data": {}}'}},
 'vehicle_window_control': {'id': 'vehicle_window_control',
                            'official_name': 'window_control',
                            'method': 'POST',
                            'path': '/api/1/vehicles/{vin}/command/window_control',
                            'category': 'control',
                            'domain': 'vehicle',
                            'parameters': {'type': 'object',
                                           'properties': {'vin': {'type': 'string',
                                                                  'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                          'lat': {'type': 'number', 'minimum': -90, 'maximum': 90},
                                                          'lon': {'type': 'number',
                                                                  'minimum': -180,
                                                                  'maximum': 180},
                                                          'command': {'type': 'string',
                                                                      'description': 'vent或close。',
                                                                      'enum': ['vent', 'close']}},
                                           'required': ['command'],
                                           'additionalProperties': False},
                            'parameter_locations': {'vin': 'path',
                                                    'lat': 'body',
                                                    'lon': 'body',
                                                    'command': 'body'},
                            'scopes': ['vehicle_cmds'],
                            'transport': 'command_proxy',
                            'requires_confirmation': True,
                            'description_zh': '控制车窗',
                            'examples_zh': ['把车窗开到通风位置'],
                            'limitations': ['控制停放车辆的车窗。支持的命令: '
                                            'vent和close。关闭时，指定用户的纬度和经度，以确保它们在车辆的范围内（除非这是M3平台车辆）。'],
                            'official_description_en': 'Control the windows of a parked vehicle. Supported '
                                                       'commands: vent and close. When closing, specify lat and '
                                                       'lon of user to ensure they are within range of vehicle '
                                                       '(unless this is an M3 platform vehicle).',
                            'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-commands',
                            'source_group': 'vehicle-commands',
                            'user_facing': True,
                            'enabled': True,
                            'token_type': 'user',
                            'success_rule': 'result_true',
                            'response_format': 'json',
                            'request_example': {'lat': 45, 'lon': 45, 'command': 'close'}},
 'vehicle_vehicle': {'id': 'vehicle_vehicle',
                     'official_name': 'vehicle',
                     'method': 'GET',
                     'path': '/api/1/vehicles/{vin}',
                     'category': 'query',
                     'domain': 'vehicle',
                     'parameters': {'type': 'object',
                                    'properties': {'vin': {'type': 'string',
                                                           'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                    'required': [],
                                    'additionalProperties': False},
                     'parameter_locations': {'vin': 'path'},
                     'scopes': ['vehicle_device_data'],
                     'transport': 'rest',
                     'requires_confirmation': False,
                     'description_zh': '查询车辆基本信息',
                     'examples_zh': ['看看这辆车的基本信息和在线状态'],
                     'limitations': ['返回车辆信息。报告 granular_access.hide_private 为 true 的车辆未被授权共享位置数据。'],
                     'official_description_en': 'Returns information about a vehicle. Vehicles reporting '
                                                'granular_access.hide_private as true are not authorized to share '
                                                'location data.',
                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                     'source_group': 'vehicle-endpoints',
                     'user_facing': True,
                     'enabled': True,
                     'token_type': 'user',
                     'success_rule': 'http_2xx',
                     'response_format': 'json'},
 'vehicle_list': {'id': 'vehicle_list',
                  'official_name': 'list',
                  'method': 'GET',
                  'path': '/api/1/vehicles',
                  'category': 'query',
                  'domain': 'vehicle',
                  'parameters': {'type': 'object',
                                 'properties': {'page': {'type': 'integer', 'description': '页号'},
                                                'per_page': {'type': 'integer', 'description': '每页数量'}},
                                 'required': [],
                                 'additionalProperties': False},
                  'parameter_locations': {'page': 'query', 'per_page': 'query'},
                  'scopes': ['vehicle_device_data'],
                  'transport': 'rest',
                  'requires_confirmation': False,
                  'description_zh': '列出已授权车辆',
                  'examples_zh': ['列出我账户下已授权的车辆'],
                  'limitations': ['返回此账户下车辆的列表。默认页面大小为100。报告 granular_access.hide_private 为 true 的车辆未被授权共享位置数据。'],
                  'official_description_en': 'Returns vehicles belonging to the account. This endpoint is '
                                             'paginated with a default page size of 100 vehicles. Vehicles '
                                             'reporting granular_access.hide_private as true are not authorized '
                                             'to share location data.',
                  'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                  'source_group': 'vehicle-endpoints',
                  'user_facing': True,
                  'enabled': True,
                  'token_type': 'user',
                  'success_rule': 'http_2xx',
                  'response_format': 'json'},
 'vehicle_drivers': {'id': 'vehicle_drivers',
                     'official_name': 'drivers',
                     'method': 'GET',
                     'path': '/api/1/vehicles/{vin}/drivers',
                     'category': 'query',
                     'domain': 'vehicle',
                     'parameters': {'type': 'object',
                                    'properties': {'vin': {'type': 'string',
                                                           'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                    'required': [],
                                    'additionalProperties': False},
                     'parameter_locations': {'vin': 'path'},
                     'scopes': ['vehicle_device_data'],
                     'transport': 'rest',
                     'requires_confirmation': False,
                     'description_zh': '查询授权驾驶员',
                     'examples_zh': ['看看这辆车有谁可以驾驶'],
                     'limitations': ['返回车辆的所有允许的驾驶员。该端点仅供车主使用。'],
                     'official_description_en': 'Returns all allowed drivers for a vehicle. This endpoint is only '
                                                'available for the vehicle owner.',
                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                     'source_group': 'vehicle-endpoints',
                     'user_facing': True,
                     'enabled': True,
                     'token_type': 'user',
                     'success_rule': 'http_2xx',
                     'response_format': 'json'},
 'vehicle_drivers_remove': {'id': 'vehicle_drivers_remove',
                            'official_name': 'drivers remove',
                            'method': 'DELETE',
                            'path': '/api/1/vehicles/{vin}/drivers',
                            'category': 'control',
                            'domain': 'vehicle',
                            'parameters': {'type': 'object',
                                           'properties': {'vin': {'type': 'string',
                                                                  'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                          'share_user_id': {'type': 'integer',
                                                                            'description': 'user id from a '
                                                                                           'share'}},
                                           'required': ['share_user_id'],
                                           'additionalProperties': False},
                            'parameter_locations': {'vin': 'path', 'share_user_id': 'query'},
                            'scopes': ['vehicle_cmds'],
                            'transport': 'rest',
                            'requires_confirmation': True,
                            'description_zh': '移除指定授权驾驶员',
                            'examples_zh': ['移除这辆车中我指定的驾驶员'],
                            'limitations': ['取消驾驶员对车辆的访问。共享用户只能删除自己的访问权限。所有者可以删除共享访问权限或自己的访问权限。'],
                            'official_description_en': 'Removes driver access from a vehicle. Share users can '
                                                       'only remove their own access. Owners can remove share '
                                                       'access or their own.',
                            'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                            'source_group': 'vehicle-endpoints',
                            'user_facing': True,
                            'enabled': True,
                            'token_type': 'user',
                            'success_rule': 'http_2xx',
                            'response_format': 'json'},
 'vehicle_mobile_enabled': {'id': 'vehicle_mobile_enabled',
                            'official_name': 'mobile_enabled',
                            'method': 'GET',
                            'path': '/api/1/vehicles/{vin}/mobile_enabled',
                            'category': 'query',
                            'domain': 'vehicle',
                            'parameters': {'type': 'object',
                                           'properties': {'vin': {'type': 'string',
                                                                  'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                           'required': [],
                                           'additionalProperties': False},
                            'parameter_locations': {'vin': 'path'},
                            'scopes': ['vehicle_cmds'],
                            'transport': 'rest',
                            'requires_confirmation': False,
                            'description_zh': '查询手机远程访问开关',
                            'examples_zh': ['检查车里是否允许手机远程访问'],
                            'limitations': ['返回车辆是否启用移动端设备（如APP）访问。'],
                            'official_description_en': 'Returns whether or not mobile access is enabled for the '
                                                       'vehicle.',
                            'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                            'source_group': 'vehicle-endpoints',
                            'user_facing': True,
                            'enabled': True,
                            'token_type': 'user',
                            'success_rule': 'http_2xx',
                            'response_format': 'json'},
 'vehicle_nearby_charging_sites': {'id': 'vehicle_nearby_charging_sites',
                                   'official_name': 'nearby_charging_sites',
                                   'method': 'GET',
                                   'path': '/api/1/vehicles/{vin}/nearby_charging_sites',
                                   'category': 'query',
                                   'domain': 'vehicle',
                                   'parameters': {'type': 'object',
                                                  'properties': {'vin': {'type': 'string',
                                                                         'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                        'VIN。'},
                                                                 'count': {'type': 'integer',
                                                                           'description': '返回总数'},
                                                                 'radius': {'type': 'integer',
                                                                            'description': '半径（英里）'},
                                                                 'detail': {'type': 'boolean',
                                                                            'description': '包括站点详细信息'}},
                                                  'required': [],
                                                  'additionalProperties': False},
                                   'parameter_locations': {'vin': 'path',
                                                           'count': 'query',
                                                           'radius': 'query',
                                                           'detail': 'query'},
                                   'scopes': ['vehicle_device_data'],
                                   'transport': 'rest',
                                   'requires_confirmation': False,
                                   'description_zh': '查询附近充电站',
                                   'examples_zh': ['看看车辆附近有哪些超级充电站'],
                                   'limitations': ['返回车辆当前位置附近的充电站。'],
                                   'official_description_en': 'Returns the charging sites near the current '
                                                              'location of the vehicle.',
                                   'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                   'source_group': 'vehicle-endpoints',
                                   'user_facing': True,
                                   'enabled': True,
                                   'token_type': 'user',
                                   'success_rule': 'http_2xx',
                                   'response_format': 'json'},
 'vehicle_recent_alerts': {'id': 'vehicle_recent_alerts',
                           'official_name': 'recent_alerts',
                           'method': 'GET',
                           'path': '/api/1/vehicles/{vin}/recent_alerts',
                           'category': 'query',
                           'domain': 'vehicle',
                           'parameters': {'type': 'object',
                                          'properties': {'vin': {'type': 'string',
                                                                 'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                          'required': [],
                                          'additionalProperties': False},
                           'parameter_locations': {'vin': 'path'},
                           'scopes': ['vehicle_device_data'],
                           'transport': 'rest',
                           'requires_confirmation': False,
                           'description_zh': '查询近期车辆告警',
                           'examples_zh': ['查看车辆最近的告警'],
                           'limitations': ['最近警报列表'],
                           'official_description_en': 'List of recent alerts',
                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                           'source_group': 'vehicle-endpoints',
                           'user_facing': True,
                           'enabled': True,
                           'token_type': 'user',
                           'success_rule': 'http_2xx',
                           'response_format': 'json'},
 'vehicle_data_report': {'id': 'vehicle_data_report',
                         'official_name': 'data_report',
                         'method': 'GET',
                         'path': '/api/1/vehicles/{vin}/data_report',
                         'category': 'query',
                         'domain': 'vehicle',
                         'parameters': {'type': 'object',
                                        'properties': {'vin': {'type': 'string',
                                                               'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                        'required': [],
                                        'additionalProperties': False},
                         'parameter_locations': {'vin': 'path'},
                         'scopes': ['vehicle_device_data'],
                         'transport': 'rest',
                         'requires_confirmation': False,
                         'description_zh': '查询车辆数据报告进度',
                         'examples_zh': ['查一下之前申请的车辆数据报告好了没有'],
                         'limitations': ['仅获 Tesla 批准的合作伙伴可用，使用 partner token；仅北美开放，欧洲和中国返回 404。',
                                         '列出 VIN 的历史数据报告请求（摄像头录像、EDR '
                                         '和车辆数据）。此端点只能使用[合作伙伴令牌](/docs/fleet-api/authentication/partner-tokens)访问，且仅对受支持的合作伙伴开放。仅在北美可用；欧盟和中国返回 '
                                         '404（not available in this region）。空的 requests 列表表示该 VIN 尚无报告。'],
                         'official_description_en': 'Lists historical data-report requests for a VIN (camera '
                                                    'recordings, EDR, and vehicle data). This endpoint can only '
                                                    'be accessed with [Partner '
                                                    'Tokens](/docs/fleet-api/authentication/partner-tokens) and '
                                                    'is only for supported partners. Available in North America; '
                                                    'EU and China return 404 (not available in this region). An '
                                                    'empty requests list means no reports exist for that VIN.',
                         'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                         'source_group': 'vehicle-endpoints',
                         'user_facing': True,
                         'enabled': True,
                         'token_type': 'partner',
                         'success_rule': 'http_2xx',
                         'response_format': 'json'},
 'vehicle_data_report_request': {'id': 'vehicle_data_report_request',
                                 'official_name': 'data_report request',
                                 'method': 'POST',
                                 'path': '/api/1/vehicles/{vin}/data_report',
                                 'category': 'control',
                                 'domain': 'vehicle',
                                 'parameters': {'type': 'object',
                                                'properties': {'vin': {'type': 'string',
                                                                       'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                               'start_date': {'type': 'string',
                                                                              'description': '报告窗口开始日期（YYYY-MM-DD）。',
                                                                              'example': '2024-01-01'},
                                                               'end_date': {'type': 'string',
                                                                            'description': '报告窗口结束日期（YYYY-MM-DD）。',
                                                                            'example': '2024-01-31'}},
                                                'required': ['end_date', 'start_date'],
                                                'additionalProperties': False},
                                 'parameter_locations': {'vin': 'path', 'start_date': 'body', 'end_date': 'body'},
                                 'scopes': ['vehicle_device_data'],
                                 'transport': 'rest',
                                 'requires_confirmation': True,
                                 'description_zh': '申请车辆数据报告',
                                 'examples_zh': ['申请我指定日期范围的车辆数据报告'],
                                 'limitations': ['仅获 Tesla 批准的合作伙伴可用，使用 partner token；仅北美开放，欧洲和中国返回 404。',
                                                 '为 VIN '
                                                 '和日期范围请求一份新的历史数据报告。此端点只能使用[合作伙伴令牌](/docs/fleet-api/authentication/partner-tokens)访问，且仅对受支持的合作伙伴开放。仅在北美可用；欧盟和中国返回 '
                                                 '404（not available in this region）。'],
                                 'official_description_en': 'Requests a new historical data report for a VIN and '
                                                            'date range. This endpoint can only be accessed with '
                                                            '[Partner '
                                                            'Tokens](/docs/fleet-api/authentication/partner-tokens) '
                                                            'and is only for supported partners. Available in '
                                                            'North America; EU and China return 404 (not '
                                                            'available in this region).',
                                 'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                 'source_group': 'vehicle-endpoints',
                                 'user_facing': True,
                                 'enabled': True,
                                 'token_type': 'partner',
                                 'success_rule': 'http_2xx',
                                 'response_format': 'json'},
 'vehicle_service_data': {'id': 'vehicle_service_data',
                          'official_name': 'service_data',
                          'method': 'GET',
                          'path': '/api/1/vehicles/{vin}/service_data',
                          'category': 'query',
                          'domain': 'vehicle',
                          'parameters': {'type': 'object',
                                         'properties': {'vin': {'type': 'string',
                                                                'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                         'required': [],
                                         'additionalProperties': False},
                          'parameter_locations': {'vin': 'path'},
                          'scopes': ['vehicle_device_data'],
                          'transport': 'rest',
                          'requires_confirmation': False,
                          'description_zh': '查询车辆服务状态',
                          'examples_zh': ['查一下这辆车的维修服务状态'],
                          'limitations': ['获取有关车辆维护状态的信息。'],
                          'official_description_en': 'Fetches information about the service status of the '
                                                     'vehicle.',
                          'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                          'source_group': 'vehicle-endpoints',
                          'user_facing': True,
                          'enabled': True,
                          'token_type': 'user',
                          'success_rule': 'http_2xx',
                          'response_format': 'json'},
 'vehicle_service_history': {'id': 'vehicle_service_history',
                             'official_name': 'service_history',
                             'method': 'GET',
                             'path': '/api/1/vehicles/{vin}/service_history',
                             'category': 'query',
                             'domain': 'vehicle',
                             'parameters': {'type': 'object',
                                            'properties': {'vin': {'type': 'string',
                                                                   'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                           'page': {'type': 'integer', 'description': '页号'},
                                                           'per_page': {'type': 'integer', 'description': '每页数量'}},
                                            'required': [],
                                            'additionalProperties': False},
                             'parameter_locations': {'vin': 'path', 'page': 'query', 'per_page': 'query'},
                             'scopes': ['vehicle_device_data'],
                             'transport': 'rest',
                             'requires_confirmation': False,
                             'description_zh': '查询历史维修记录',
                             'examples_zh': ['查一下这辆车已完成的维修记录'],
                             'limitations': ['返回 Tesla 应用的维修历史中显示的车辆维修记录，按 completed_at 从新到旧排序。只返回已结束的维修：status 为 '
                                             'delivered 或 diverted，visit_type 为 service_center、mobile、body_shop 或 '
                                             'collision_partner。时间为 UTC 时区的 ISO 8601 格式。\n'
                                             '\n'
                                             '分页：\n'
                                             '- per_page 取值 1 到 50（默认 20）。\n'
                                             '- 持续读取下一页，直到 pagination.next 为 null。每页包含 0 到 per_page '
                                             '个条目，pagination.count 和 pagination.pages 始终为 null。\n'
                                             '- 请按 service_visit_id 去重：如果读取期间有维修完成，同一条目可能出现在相邻两页中。\n'
                                             '- 增量同步：从第 1 页开始读取，直到 completed_at 早于上次同步的时间。\n'
                                             '\n'
                                             '如需某次维修的工作内容和费用，请使用 [service_history '
                                             'visit](/docs/fleet-api/endpoints/vehicle-endpoints#service-history-visit)。\n'
                                             '\n'
                                             '历史记录从 Tesla '
                                             '记录中当前车主的开始日期起算。对于企业账户，从该日期与车辆加入该账户的日期中较晚者起算。部分车辆记录的开始日期晚于购车日期。如果 '
                                             'Tesla 没有该车辆的开始日期，返回 403；如果维修历史暂时不可用，返回 503。'],
                             'official_description_en': 'Returns the service visits of the vehicle that the Tesla '
                                                        'app shows in its service history, newest first by '
                                                        'completed_at. Only finished visits are returned: status '
                                                        'is delivered or diverted, and visit_type is '
                                                        'service_center, mobile, body_shop or collision_partner. '
                                                        'Times are ISO 8601 in UTC.\n'
                                                        '\n'
                                                        'Paging:\n'
                                                        '- per_page is 1 to 50 (default 20).\n'
                                                        '- Read pages until pagination.next is null. A page holds '
                                                        '0 to per_page items, and pagination.count and '
                                                        'pagination.pages are always null.\n'
                                                        '- De-duplicate by service_visit_id: a visit that '
                                                        'completes during a read can show on two pages.\n'
                                                        '- Incremental sync: read from page 1 until completed_at '
                                                        'is older than your last sync.\n'
                                                        '\n'
                                                        'Use [service_history '
                                                        'visit](/docs/fleet-api/endpoints/vehicle-endpoints#service-history-visit) '
                                                        'for the work performed and the cost of a visit.\n'
                                                        '\n'
                                                        "The history starts at the current owner's start date in "
                                                        'Tesla records. For a business account, it starts at the '
                                                        'later of that date and the date the vehicle joined the '
                                                        'account. For some vehicles, the recorded start date is '
                                                        'later than the purchase date. Returns 403 when Tesla has '
                                                        'no start date for the vehicle, and 503 when service '
                                                        'history is temporarily unavailable.',
                             'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                             'source_group': 'vehicle-endpoints',
                             'user_facing': True,
                             'enabled': True,
                             'token_type': 'user',
                             'success_rule': 'http_2xx',
                             'response_format': 'json'},
 'vehicle_service_history_visit': {'id': 'vehicle_service_history_visit',
                                   'official_name': 'service_history visit',
                                   'method': 'GET',
                                   'path': '/api/1/vehicles/{vin}/service_history/{service_visit_id}',
                                   'category': 'query',
                                   'domain': 'vehicle',
                                   'parameters': {'type': 'object',
                                                  'properties': {'vin': {'type': 'string',
                                                                         'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                        'VIN。'},
                                                                 'service_visit_id': {'type': 'integer',
                                                                                      'description': '维修记录的 ID，来自 '
                                                                                                     'service_history。'}},
                                                  'required': ['service_visit_id'],
                                                  'additionalProperties': False},
                                   'parameter_locations': {'vin': 'path', 'service_visit_id': 'path'},
                                   'scopes': ['vehicle_device_data'],
                                   'transport': 'rest',
                                   'requires_confirmation': False,
                                   'description_zh': '查询指定维修详情',
                                   'examples_zh': ['查看我选中的那次维修详情'],
                                   'limitations': ['返回车辆的一次维修记录，包含 service_history 的字段以及所做的工作和费用。\n'
                                                   '- work_items：每项维修纠正对应一个条目，包含 correction_code、description 和 '
                                                   'pay_type（customer_pay、warranty、goodwill、service_plan、adjustment_program '
                                                   '或 other）。\n'
                                                   '- cost：最终发票以 currency 计的合计：subtotal、tax、total、paid 和 '
                                                   'due。企业账户可获得其所有维修的费用。司机可获得自己支付的维修的费用，由企业账户支付时为 null。\n'
                                                   '\n'
                                                   '工作内容和费用来自 visit_type 为 service_center、mobile 或 body_shop 的 '
                                                   'delivered 维修的最终发票。其他维修以及没有最终发票的维修返回 work_items: [] 和 cost: '
                                                   'null。接受 service_history 为该车辆返回的任何 service_visit_id。其他 ID 返回 '
                                                   '404。'],
                                   'official_description_en': 'Returns one service visit of the vehicle, with the '
                                                              'fields of service_history plus the work performed '
                                                              'and its cost.\n'
                                                              '- work_items: one item per correction performed, '
                                                              'with correction_code, description and pay_type '
                                                              '(customer_pay, warranty, goodwill, service_plan, '
                                                              'adjustment_program or other).\n'
                                                              '- cost: the totals of the final invoice in '
                                                              'currency: subtotal, tax, total, paid and due. '
                                                              'Business accounts get the cost of all their '
                                                              'visits. Drivers get the cost of the visits they '
                                                              'pay, and null when a business account pays.\n'
                                                              '\n'
                                                              'Work items and cost come from the final invoice of '
                                                              'a delivered visit with visit_type service_center, '
                                                              'mobile or body_shop. Other visits, and visits with '
                                                              'no final invoice, return work_items: [] and cost: '
                                                              'null. Accepts any service_visit_id that '
                                                              'service_history returns for this vehicle. Other '
                                                              'IDs return 404.',
                                   'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                   'source_group': 'vehicle-endpoints',
                                   'user_facing': True,
                                   'enabled': True,
                                   'token_type': 'user',
                                   'success_rule': 'http_2xx',
                                   'response_format': 'json'},
 'vehicle_signed_command': {'id': 'vehicle_signed_command',
                            'official_name': 'signed_command',
                            'method': 'POST',
                            'path': '/api/1/vehicles/{vin}/signed_command',
                            'category': 'admin',
                            'domain': 'vehicle',
                            'parameters': {'type': 'object',
                                           'properties': {'vin': {'type': 'string',
                                                                  'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                          'routable_message': {'type': 'string',
                                                                               'description': 'Base64 encoded '
                                                                                              'Tesla Vehicle '
                                                                                              'Command Protocol '
                                                                                              'message.'}},
                                           'required': ['routable_message'],
                                           'additionalProperties': False},
                            'parameter_locations': {'vin': 'path', 'routable_message': 'body'},
                            'scopes': ['vehicle_cmds', 'vehicle_charging_cmds', 'vehicle_device_data'],
                            'transport': 'signed_transport',
                            'requires_confirmation': True,
                            'description_zh': '提交已签名车辆命令消息',
                            'examples_zh': ['内部协议传输口，不单独暴露'],
                            'limitations': ['内部签名协议传输口；不作为独立 Live 用户功能，不能由模型伪造签名。',
                                            '向车辆发送特斯拉车辆命令协议。请参阅车辆命令SDK了解更多信息。'],
                            'official_description_en': 'Signed Commands is a generic endpoint replacing legacy '
                                                       'commands. It accepts any of the scopes listed above, '
                                                       'depending on the type of command. It uses the Tesla '
                                                       'Vehicle Command Protocol to execute commands on a '
                                                       'vehicle. Please see the vehicle command SDK - '
                                                       'tesla-http-proxy for more information.',
                            'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                            'source_group': 'vehicle-endpoints',
                            'user_facing': False,
                            'enabled': True,
                            'token_type': 'user',
                            'success_rule': 'http_2xx',
                            'response_format': 'json',
                            'internal_only': True},
 'vehicle_specs': {'id': 'vehicle_specs',
                   'official_name': 'specs',
                   'method': 'GET',
                   'path': '/api/1/vehicles/{vin}/specs',
                   'category': 'query',
                   'domain': 'vehicle',
                   'parameters': {'type': 'object',
                                  'properties': {'vin': {'type': 'string',
                                                         'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                  'required': [],
                                  'additionalProperties': False},
                   'parameter_locations': {'vin': 'path'},
                   'scopes': ['vehicle_specs'],
                   'transport': 'rest',
                   'requires_confirmation': False,
                   'description_zh': '查询车辆销售规格及电池估计',
                   'examples_zh': ['查询这辆车的销售规格及可用的电池估计'],
                   'limitations': ['仅 partner token，需独立 vehicle_specs scope，不要求车主授权；每次成功返回按官方价格收取 0.10 '
                                   '美元。电池健康度、容量等为估计值，部分字段和时间戳可为空。',
                                   '返回车辆在销售时记录的规格信息，以及当前可用的电池健康估算值。此端点只能使用[合作伙伴令牌](/docs/fleet-api/authentication/partner-tokens)访问，并且无需车主授权即可用于任何车辆。\n'
                                   '\n'
                                   '电池相关字段为来自车辆遥测的当前估算值。如果尚无估算值，这些字段可能为 null。\n'
                                   '- batteryCapacityKwh：当前估算的可用（净）电池能量（kWh）。\n'
                                   '- batterySoH：相对于出厂可用能量的剩余可用能量百分比。电池使用初期即使容量略低于出厂值，该值也可能显示为 100%。\n'
                                   '- batterySoHTimestamp：最近一次电池容量估算的 UTC 时间戳。'],
                   'official_description_en': 'Returns vehicle specifications as recorded at the time of sale, '
                                              'plus current battery health estimates when available. This '
                                              'endpoint has special pricing: $0.10 per successful result.This '
                                              'endpoint can only be accessed with [Partner '
                                              'Tokens](/docs/fleet-api/authentication/partner-tokens) and can be '
                                              'used for any vehicle without owner authorization.\n'
                                              '\n'
                                              'Battery fields are current estimates from vehicle telemetry. They '
                                              'may be null if no estimate is available.\n'
                                              '- batteryCapacityKwh: Current estimated usable (net) pack energy '
                                              'in kWh.\n'
                                              '- batterySoH: Remaining usable energy as a percentage of '
                                              'beginning-of-life usable energy. Early in pack life this value may '
                                              'be rounded to 100%.\n'
                                              '- batterySoHTimestamp: UTC timestamp of the latest battery '
                                              'capacity estimate.',
                   'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-management',
                   'source_group': 'vehicle-management',
                   'user_facing': True,
                   'enabled': True,
                   'token_type': 'partner',
                   'success_rule': 'http_2xx',
                   'response_format': 'json',
                   'estimated_cost_usd': 0.1},
 'vehicle_vehicle_data': {'id': 'vehicle_vehicle_data',
                          'official_name': 'vehicle_data',
                          'method': 'GET',
                          'path': '/api/1/vehicles/{vin}/vehicle_data',
                          'category': 'query',
                          'domain': 'vehicle',
                          'parameters': {'type': 'object',
                                         'properties': {'vin': {'type': 'string',
                                                                'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                        'endpoints': {'type': 'string',
                                                                      'description': "采用URL编码、分号分隔值的字符串。可以有包含多个以下值：'charge_state', "
                                                                                     "'climate_state', "
                                                                                     "'closures_state', "
                                                                                     "'drive_state', "
                                                                                     "'gui_settings', "
                                                                                     "'location_data', "
                                                                                     "'charge_schedule_data', "
                                                                                     "'preconditioning_schedule_data', "
                                                                                     "'vehicle_config', "
                                                                                     "'vehicle_state', "
                                                                                     "'vehicle_data_combo'. "
                                                                                     "'location_data' and "
                                                                                     "'location_state'这两个endpoint需要vehicle_location授权范围。当调用方是 "
                                                                                     'granular_access.hide_private '
                                                                                     '为 true 的车辆共享时，响应中仍会省略位置。'}},
                                         'required': [],
                                         'additionalProperties': False},
                          'parameter_locations': {'vin': 'path', 'endpoints': 'query'},
                          'scopes': ['vehicle_device_data', 'vehicle_location'],
                          'transport': 'rest',
                          'requires_confirmation': False,
                          'description_zh': '查询车辆实时数据',
                          'examples_zh': ['查一下车子现在的电量和位置'],
                          'limitations': ['对车辆进行实时呼叫。如果车辆离线，对于运行固件版本2023.38+的车辆，需要location_data来获取车辆位置。这将导致位置共享图标显示在车辆UI上。当授权用户是 '
                                          'granular_access.hide_private 为 true 的车辆共享时，即使已授予 vehicle_location '
                                          '范围，响应中也不会返回位置。'],
                          'official_description_en': 'Makes a live call to the vehicle to fetch realtime '
                                                     'information. Regularly polling this endpoint is not '
                                                     'recommended and will be expensive. Instead, [Fleet '
                                                     'Telemetry](/docs/fleet-api/fleet-telemetry) provides an '
                                                     'efficient data stream for online vehicles.\n'
                                                     '\n'
                                                     'For vehicles running firmware versions 2023.38+, '
                                                     'location_data is required to fetch vehicle location. This '
                                                     'will result in a location sharing icon to show on the '
                                                     'vehicle UI.\n'
                                                     '\n'
                                                     'Location is omitted when the authorized user is a vehicle '
                                                     'share with granular_access.hide_private set to true, even '
                                                     'if the vehicle_location scope is granted.',
                          'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                          'source_group': 'vehicle-endpoints',
                          'user_facing': True,
                          'enabled': True,
                          'token_type': 'user',
                          'success_rule': 'http_2xx',
                          'response_format': 'json'},
 'vehicle_vehicle_data_cached': {'id': 'vehicle_vehicle_data_cached',
                                 'official_name': 'vehicle_data_cached',
                                 'method': 'GET',
                                 'path': '/api/1/vehicles/{vin}/vehicle_data_cached',
                                 'category': 'query',
                                 'domain': 'vehicle',
                                 'parameters': {'type': 'object',
                                                'properties': {'vin': {'type': 'string',
                                                                       'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                                'required': [],
                                                'additionalProperties': False},
                                 'parameter_locations': {'vin': 'path'},
                                 'scopes': ['vehicle_device_data'],
                                 'transport': 'rest',
                                 'requires_confirmation': False,
                                 'description_zh': '查询缓存车辆数据',
                                 'examples_zh': ['不唤醒车辆，看看最近缓存的电量'],
                                 'limitations': ['返回车辆最近一次上报给 Tesla 的数据，不会呼叫车辆。车辆休眠或离线时也可使用，且不会唤醒车辆。\n'
                                                 '\n'
                                                 '响应包含 charge_state、climate_state、gui_settings 和 vehicle_state '
                                                 '数据块中的部分 vehicle_data 字段，取值与 vehicle_data 相同。响应中不包含 '
                                                 'drive_state、位置数据和媒体信息。\n'
                                                 '\n'
                                                 '数据可能是数小时前的：请查看每个数据块的 timestamp。如果该车辆没有缓存数据，返回 '
                                                 '404；如果该车辆不支持缓存数据，返回 412。'],
                                 'official_description_en': 'Returns the last vehicle data that the vehicle '
                                                            'reported to Tesla, without a call to the vehicle. '
                                                            'Works while the vehicle is asleep or offline, and '
                                                            'never wakes it.\n'
                                                            '\n'
                                                            'The response has a subset of the vehicle_data keys '
                                                            'in the charge_state, climate_state, gui_settings and '
                                                            'vehicle_state blocks, with the same values as '
                                                            'vehicle_data. It never contains drive_state, '
                                                            'location data or media information.\n'
                                                            '\n'
                                                            'The data can be hours old: check the timestamp of '
                                                            'each block. Returns 404 when no cached data exists '
                                                            'for the vehicle, and 412 for a vehicle that does not '
                                                            'support cached data.',
                                 'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                 'source_group': 'vehicle-endpoints',
                                 'user_facing': True,
                                 'enabled': True,
                                 'token_type': 'user',
                                 'success_rule': 'http_2xx',
                                 'response_format': 'json'},
 'vehicle_release_notes': {'id': 'vehicle_release_notes',
                           'official_name': 'release notes',
                           'method': 'GET',
                           'path': '/api/1/vehicles/{vin}/release_notes',
                           'category': 'query',
                           'domain': 'vehicle',
                           'parameters': {'type': 'object',
                                          'properties': {'vin': {'type': 'string',
                                                                 'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'},
                                                         'staged': {'type': 'boolean',
                                                                    'description': '设置为 true 时返回即将发布的软件更新版本说明'},
                                                         'language': {'type': 'integer', 'description': '语言环境'}},
                                          'required': [],
                                          'additionalProperties': False},
                           'parameter_locations': {'vin': 'path', 'staged': 'query', 'language': 'query'},
                           'scopes': ['vehicle_device_data'],
                           'transport': 'rest',
                           'requires_confirmation': False,
                           'description_zh': '查询车辆软件发行说明',
                           'examples_zh': ['看看这次车辆软件更新有什么变化'],
                           'limitations': ['返回固件的版本信息'],
                           'official_description_en': 'Returns firmware release notes.',
                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                           'source_group': 'vehicle-endpoints',
                           'user_facing': True,
                           'enabled': True,
                           'token_type': 'user',
                           'success_rule': 'http_2xx',
                           'response_format': 'json'},
 'vehicle_wake_up': {'id': 'vehicle_wake_up',
                     'official_name': 'wake_up',
                     'method': 'POST',
                     'path': '/api/1/vehicles/{vin}/wake_up',
                     'category': 'control',
                     'domain': 'vehicle',
                     'parameters': {'type': 'object',
                                    'properties': {'vin': {'type': 'string',
                                                           'description': '车辆 VIN；省略时使用应用中已配置的 VIN。'}},
                                    'required': [],
                                    'additionalProperties': False},
                     'parameter_locations': {'vin': 'path'},
                     'scopes': ['vehicle_device_data'],
                     'transport': 'rest',
                     'requires_confirmation': False,
                     'description_zh': '唤醒车辆',
                     'examples_zh': ['唤醒我的车'],
                     'limitations': ['将车辆从睡眠状态唤醒，睡眠状态能最大限度减少闲置能耗。'],
                     'official_description_en': 'Wakes the vehicle from sleep, which is a state to minimize idle '
                                                'energy consumption.',
                     'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                     'source_group': 'vehicle-endpoints',
                     'user_facing': True,
                     'enabled': True,
                     'token_type': 'user',
                     'success_rule': 'http_2xx',
                     'response_format': 'json'},
 'vehicle_fleet_telemetry_config_get': {'id': 'vehicle_fleet_telemetry_config_get',
                                        'official_name': 'fleet_telemetry_config get',
                                        'method': 'GET',
                                        'path': '/api/1/vehicles/{vin}/fleet_telemetry_config',
                                        'category': 'query',
                                        'domain': 'vehicle',
                                        'parameters': {'type': 'object',
                                                       'properties': {'vin': {'type': 'string',
                                                                              'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                             'VIN。'}},
                                                       'required': [],
                                                       'additionalProperties': False},
                                        'parameter_locations': {'vin': 'path'},
                                        'scopes': ['vehicle_device_data', 'vehicle_location'],
                                        'transport': 'rest',
                                        'requires_confirmation': False,
                                        'description_zh': '查询车辆遥测配置',
                                        'examples_zh': ['查看这辆车当前的遥测配置'],
                                        'limitations': ["Fetches a vehicle's fleet telemetry config. synced set "
                                                        'to true means the vehicle has adopted the target config. '
                                                        'synced set to false means the vehicle will attempt to '
                                                        'adopt the target config when it next establishes a '
                                                        'backend connection. Note that if vehicle only allows 3 '
                                                        'partners per vehicle for streaming via fleet telemetry. '
                                                        'If limit_reached set to true, vehicle has reached max '
                                                        'supported applications and new fleet streaming requests '
                                                        'cannot be added to the vehicle'],
                                        'official_description_en': "Fetches a vehicle's fleet telemetry config. "
                                                                   'synced set to true means the vehicle has '
                                                                   'adopted the target config. synced set to '
                                                                   'false means the vehicle will attempt to adopt '
                                                                   'the target config when it next establishes a '
                                                                   'backend connection. Note that the vehicle '
                                                                   'only allows 3 configurations per vehicle for '
                                                                   'streaming via fleet telemetry. If '
                                                                   'limit_reached set to true, vehicle has '
                                                                   'reached max supported applications and new '
                                                                   'fleet telemetry requests cannot be added to '
                                                                   'the vehicle.',
                                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                        'source_group': 'vehicle-endpoints',
                                        'user_facing': True,
                                        'enabled': True,
                                        'token_type': 'user',
                                        'success_rule': 'http_2xx',
                                        'response_format': 'json'},
 'vehicle_fleet_telemetry_config_delete': {'id': 'vehicle_fleet_telemetry_config_delete',
                                           'official_name': 'fleet_telemetry_config delete',
                                           'method': 'DELETE',
                                           'path': '/api/1/vehicles/{vin}/fleet_telemetry_config',
                                           'category': 'admin',
                                           'domain': 'vehicle',
                                           'parameters': {'type': 'object',
                                                          'properties': {'vin': {'type': 'string',
                                                                                 'description': '车辆 '
                                                                                                'VIN；省略时使用应用中已配置的 '
                                                                                                'VIN。'}},
                                                          'required': [],
                                                          'additionalProperties': False},
                                           'parameter_locations': {'vin': 'path'},
                                           'scopes': ['vehicle_device_data'],
                                           'transport': 'rest',
                                           'requires_confirmation': True,
                                           'description_zh': '删除车辆遥测订阅配置',
                                           'examples_zh': ['停止这辆车向应用发送遥测'],
                                           'limitations': ['Disconnects vehicles to stream telemetry data to self '
                                                           'hosted fleet-telemetry server.'],
                                           'official_description_en': 'Remove a fleet telemetry configuration '
                                                                      'from a vehicle. Removes the configuration '
                                                                      'for any vehicle if called with a partner '
                                                                      'token.',
                                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                           'source_group': 'vehicle-endpoints',
                                           'user_facing': True,
                                           'enabled': True,
                                           'token_type': 'user',
                                           'success_rule': 'http_2xx',
                                           'response_format': 'json'},
 'vehicle_fleet_telemetry_errors': {'id': 'vehicle_fleet_telemetry_errors',
                                    'official_name': 'fleet_telemetry_errors',
                                    'method': 'GET',
                                    'path': '/api/1/vehicles/{vin}/fleet_telemetry_errors',
                                    'category': 'query',
                                    'domain': 'vehicle',
                                    'parameters': {'type': 'object',
                                                   'properties': {'vin': {'type': 'string',
                                                                          'description': '车辆 VIN；省略时使用应用中已配置的 '
                                                                                         'VIN。'}},
                                                   'required': [],
                                                   'additionalProperties': False},
                                    'parameter_locations': {'vin': 'path'},
                                    'scopes': ['vehicle_device_data', 'vehicle_location'],
                                    'transport': 'rest',
                                    'requires_confirmation': False,
                                    'description_zh': '查询车辆遥测错误',
                                    'examples_zh': ['查看这辆车最近的遥测传输错误'],
                                    'limitations': ['返回最近车辆上的车队Telemetry错误'],
                                    'official_description_en': 'Returns recent fleet telemetry errors reported '
                                                               'for the specified vehicle after receiving the '
                                                               'config.',
                                    'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                    'source_group': 'vehicle-endpoints',
                                    'user_facing': True,
                                    'enabled': True,
                                    'token_type': 'user',
                                    'success_rule': 'http_2xx',
                                    'response_format': 'json'},
 'vehicle_fleet_telemetry_config_create': {'id': 'vehicle_fleet_telemetry_config_create',
                                           'official_name': 'fleet_telemetry_config create',
                                           'method': 'POST',
                                           'path': '/api/1/vehicles/fleet_telemetry_config',
                                           'category': 'admin',
                                           'domain': 'vehicle',
                                           'parameters': {'type': 'object',
                                                          'properties': {'vins': {'type': 'array',
                                                                                  'example': ['vin1', 'vin2'],
                                                                                  'description': '车辆识别号(VIN)列表。每次请求最多 '
                                                                                                 '100 个 VIN。',
                                                                                  'items': {'type': 'string'}},
                                                                         'config': {'type': 'object',
                                                                                    'description': '车辆用于连接fleet-telemetry服务器的配置.',
                                                                                    'properties': {'hostname': {'type': 'string',
                                                                                                                'example': 'test-telemetry.com',
                                                                                                                'description': '舰队遥测服务器的url，必须与注册应用程序的根域（二级+一级域）匹配'},
                                                                                                   'ca': {'type': 'string',
                                                                                                          'example': '-----BEGIN '
                                                                                                                     'CERTIFICATE-----\n'
                                                                                                                     'cert\n'
                                                                                                                     '-----END '
                                                                                                                     'CERTIFICATE-----',
                                                                                                          'description': 'fleet-telemetry服务器的公共证书颁发机构证书'},
                                                                                                   'fields': {'type': 'object',
                                                                                                              'properties': {},
                                                                                                              'additionalProperties': {'type': 'object',
                                                                                                                                       'properties': {'interval_seconds': {'type': 'integer',
                                                                                                                                                                           'example': 1800,
                                                                                                                                                                           'description': '将字段流式传输到服务器的时间间隔（以秒为单位）。详尽的清单\\可以在此链接找到.'},
                                                                                                                                                      'minimum_delta': {'type': 'integer',
                                                                                                                                                                        'example': 1,
                                                                                                                                                                        'description': '字段的值必须改变的最小量，超过此值才会被认为发生了变化。这对于经常发生微小不重要变化的字段（如充电器电压、车内温度等）非常有用。仅支持数值字段。车辆必须运行 '
                                                                                                                                                                                       '2024.44.32 '
                                                                                                                                                                                       '或更高版本的固件。'},
                                                                                                                                                      'resend_interval_seconds': {'type': 'integer',
                                                                                                                                                                                  'example': 3600,
                                                                                                                                                                                  'description': '即使字段值没有变化，也会每隔 '
                                                                                                                                                                                                 'x '
                                                                                                                                                                                                 '秒重新发送其值。车辆必须运行 '
                                                                                                                                                                                                 '2024.44.32 '
                                                                                                                                                                                                 '或更高版本的固件。'},
                                                                                                                                                      'include_fields': {'type': 'array',
                                                                                                                                                                         'example': ['GpsHeading'],
                                                                                                                                                                         'description': '每当发布此字段时，将所列字段一并包含在同一条消息中。被包含的字段无需在顶层单独配置，即使其值未变化也会重新发送。如果某字段同时作为顶层字段配置，因 '
                                                                                                                                                                                        'include_fields '
                                                                                                                                                                                        '而被发送时不会重置该顶层字段的 '
                                                                                                                                                                                        'interval_seconds。MilesSinceReset '
                                                                                                                                                                                        '和 '
                                                                                                                                                                                        'SelfDrivingMilesSinceReset '
                                                                                                                                                                                        '仅允许互相包含。需要车队流客户端版本 '
                                                                                                                                                                                        '1.3.0 '
                                                                                                                                                                                        '/ '
                                                                                                                                                                                        '固件版本 '
                                                                                                                                                                                        '2026.26.6 '
                                                                                                                                                                                        '或更高版本。',
                                                                                                                                                                         'items': {'type': 'string'}}},
                                                                                                                                       'required': ['interval_seconds'],
                                                                                                                                       'additionalProperties': False}},
                                                                                                   'alert_types': {'type': 'array',
                                                                                                                   'example': ['service'],
                                                                                                                   'description': 'fleet-telemetry服务器需要捕获的警报列表。支持的值为service, '
                                                                                                                                  'customer, '
                                                                                                                                  'service-fix。',
                                                                                                                   'items': {'type': 'string',
                                                                                                                             'enum': ['service',
                                                                                                                                      'service-fix']}},
                                                                                                   'exp': {'type': 'integer',
                                                                                                           'example': 1704067200,
                                                                                                           'description': '当前配置的过期时间（以秒为单位的纪元时间）。 '
                                                                                                                          '如果未指定，配置将无限期有效。'},
                                                                                                   'port': {'type': 'integer',
                                                                                                            'example': 4443,
                                                                                                            'description': '车队遥测服务器端口。'},
                                                                                                   'delivery_policy': {'type': 'string',
                                                                                                                       'example': 'latest',
                                                                                                                       'description': '如果设置为latest，车辆将重新发送未收到确认的消息。在重传时，所有未被确认的数据都会被发送。需要车队流客户端版本 '
                                                                                                                                      '1.0.0 '
                                                                                                                                      '/ '
                                                                                                                                      '固件版本 '
                                                                                                                                      '2024.2.6 '
                                                                                                                                      '或更高版本。需要车队遥测服务器版本 '
                                                                                                                                      '0.7.1。'}},
                                                                                    'required': ['ca',
                                                                                                 'hostname',
                                                                                                 'port'],
                                                                                    'additionalProperties': False}},
                                                          'required': ['config', 'vins'],
                                                          'additionalProperties': False},
                                           'parameter_locations': {'vins': 'body', 'config': 'body'},
                                           'scopes': ['vehicle_device_data', 'vehicle_location'],
                                           'transport': 'command_proxy',
                                           'requires_confirmation': True,
                                           'description_zh': '创建或更新车队遥测配置',
                                           'examples_zh': ['把我提供的遥测服务器配置应用到所选车辆'],
                                           'limitations': ['配置车辆以连接到自托管[fleet-telemetry](/docs/fleet-api/fleet-telemetry) '
                                                           '服务器。 该端点并发度为1（同时调用多个会返回状态429）。 '
                                                           '一次调用即可配置多辆车辆。该端点可用于创建或更新配置。如果未配置任何指定的 '
                                                           'VIN，则响应将包含“skipped_vehicles”。 VIN '
                                                           '可能被拒绝的原因：missing_key：您的虚拟钥匙尚未添加到车辆中。 '
                                                           '[分发您的公钥](https://github.com/teslamotors/vehicle-command?tab=readme-ov-file#distributing-your-public-key)。unsupported_hardware：Pre '
                                                           '-2021 Model S 和 X 不受支持。unsupported_firmware：运行固件版本早于 '
                                                           '2023.20 的车辆。max_configs：已存在五个配置的车辆。\n'
                                                           '\n'
                                                           '车辆可以配置为同时向 3 个第三方应用程序传输数据。\n'
                                                           '\n'
                                                           '当授权用户是 granular_access.hide_private 为 true '
                                                           '的车辆共享时，位置字段（Location、OriginLocation、DestinationLocation、DestinationName、RouteLine、GpsState、GpsHeading）会以 '
                                                           '403（location access not granted）被拒绝，即使已授予 '
                                                           'vehicle_location 范围。'],
                                           'official_description_en': 'Configures vehicles to connect to a '
                                                                      'self-hosted '
                                                                      '[fleet-telemetry](/docs/fleet-api/fleet-telemetry) '
                                                                      'server. This endpoint should be called '
                                                                      'through the Vehicle Command Proxy. The '
                                                                      'configured private key will be used to '
                                                                      'sign the configuration. The endpoint can '
                                                                      'be used to create or update '
                                                                      'configurations.\n'
                                                                      '\n'
                                                                      'Available fields are described on the '
                                                                      '[Available '
                                                                      'Data](/docs/fleet-api/fleet-telemetry/available-data) '
                                                                      'page.\n'
                                                                      '\n'
                                                                      'Location fields (Location, OriginLocation, '
                                                                      'DestinationLocation, DestinationName, '
                                                                      'RouteLine, GpsState, GpsHeading) are '
                                                                      'rejected with 403 (location access not '
                                                                      'granted) when the authorized user is a '
                                                                      'vehicle share with '
                                                                      'granular_access.hide_private set to true, '
                                                                      'even if the vehicle_location scope is '
                                                                      'granted.\n'
                                                                      '\n'
                                                                      '> Note: legacy applications configured '
                                                                      'using a CSR may still call this endpoint '
                                                                      'directly. It is recommended to transition '
                                                                      'to using the vehicle-command proxy.\n'
                                                                      '\n'
                                                                      'If any specified VINs are not configured, '
                                                                      'the response will include '
                                                                      'skipped_vehicles. VINs may be rejected for '
                                                                      'a few reasons:missing_key: The virtual key '
                                                                      'has not been added to the vehicle. '
                                                                      '[Distributing a public '
                                                                      'key](https://github.com/teslamotors/vehicle-command?tab=readme-ov-file#distributing-your-public-key).unsupported_hardware: '
                                                                      'Pre-2018 Model S and X are not '
                                                                      'supported.unsupported_firmware:\n'
                                                                      '  - If calling directly, vehicles running '
                                                                      'firmware version earlier than 2023.20.\n'
                                                                      '- If using the vehicle-command HTTP proxy, '
                                                                      'vehicles running firmware version earlier '
                                                                      'than 2024.26.\n'
                                                                      '- For Intel Atom based Model S or Model X, '
                                                                      'vehicles running firmware version earlier '
                                                                      'than 2025.20max_configs: Vehicles that '
                                                                      'already have five configurations present.\n'
                                                                      '\n'
                                                                      'Fleet Telemetry configuration will '
                                                                      'automatically be removed if a user revokes '
                                                                      "an application's access.",
                                           'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                           'source_group': 'vehicle-endpoints',
                                           'user_facing': True,
                                           'enabled': True,
                                           'token_type': 'user',
                                           'success_rule': 'http_2xx',
                                           'response_format': 'json'},
 'vehicle_fleet_telemetry_config_jws': {'id': 'vehicle_fleet_telemetry_config_jws',
                                        'official_name': 'fleet_telemetry_config_jws',
                                        'method': 'POST',
                                        'path': '/api/1/vehicles/fleet_telemetry_config_jws',
                                        'category': 'admin',
                                        'domain': 'vehicle',
                                        'parameters': {'type': 'object',
                                                       'properties': {'vins': {'type': 'array',
                                                                               'example': ['vin1', 'vin2'],
                                                                               'description': '车辆识别号 (VINs) '
                                                                                              '列表。每次请求最多 100 个 '
                                                                                              'VIN。',
                                                                               'items': {'type': 'string'}},
                                                                      'token': {'type': 'string',
                                                                                'description': '使用 Schnorr '
                                                                                               '签名签署的车队遥测配置。示例配置可在 '
                                                                                               '[fleet_telemetry_config '
                                                                                               'create](#fleet-telemetry-config-create) '
                                                                                               '端点中找到。',
                                                                                'example': 'jws_token'}},
                                                       'required': ['token', 'vins'],
                                                       'additionalProperties': False},
                                        'parameter_locations': {'vins': 'body', 'token': 'body'},
                                        'scopes': ['vehicle_device_data', 'vehicle_location'],
                                        'transport': 'signed_transport',
                                        'requires_confirmation': True,
                                        'description_zh': '提交签名遥测配置',
                                        'examples_zh': ['内部 JWS 传输口，不单独暴露'],
                                        'limitations': ['内部签名协议传输口；不作为独立 Live 用户功能，不能由模型伪造签名。',
                                                        '通过接受签名配置令牌，将车辆配置为连接到自托管的 '
                                                        '[fleet-telemetry](/docs/fleet-api/fleet-telemetry) 服务器。\n'
                                                        '\n'
                                                        '> **不建议直接使用此端点。**\n'
                                                        '\n'
                                                        '配置车辆的推荐方法是通过 '
                                                        '[vehicle-command](https://github.com/teslamotors/vehicle-command) '
                                                        '代理调用 [fleet_telemetry_config '
                                                        'create](#fleet-telemetry-config-create) '
                                                        '端点。这将自动使用配置的私钥对配置进行签名，并将请求转发到此端点。\n'
                                                        '\n'
                                                        '如果直接使用此端点，则必须使用 [NIST '
                                                        'P-256](https://csrc.nist.gov/csrc/media/events/workshop-on-elliptic-curve-cryptography-standards/documents/papers/session6-adalier-mehmet.pdf) '
                                                        '和 SHA-256 使用 Schnorr 签名算法创建 JWS 令牌。\n'
                                                        '\n'
                                                        'granular_access.hide_private 为 true 的车辆共享不能包含位置字段，即使已授予 '
                                                        'vehicle_location。请参阅 [fleet_telemetry_config '
                                                        'create](#fleet-telemetry-config-create)。\n'
                                                        '\n'
                                                        'VIN可能会因以下几个原因被拒绝：missing_key: 虚拟钥匙尚未添加到车辆。 '
                                                        '[分发公钥](https://github.com/teslamotors/vehicle-command?tab=readme-ov-file#distributing-your-public-key)。unsupported_hardware: '
                                                        '不支持2021年之前的Model S和X。unsupported_firmware: '
                                                        '车辆运行的固件版本早于2024.26。'],
                                        'official_description_en': 'Configures vehicles to connect to a '
                                                                   'self-hosted '
                                                                   '[fleet-telemetry](/docs/fleet-api/fleet-telemetry) '
                                                                   'server by accepting a signed configuration '
                                                                   'token.\n'
                                                                   '\n'
                                                                   '> **It is not recommended to use this '
                                                                   'endpoint directly.**\n'
                                                                   '\n'
                                                                   'The recommended approach for configuring '
                                                                   'vehicles is calling the '
                                                                   '[fleet_telemetry_config '
                                                                   'create](#fleet-telemetry-config-create) '
                                                                   'endpoint through the '
                                                                   '[vehicle-command](https://github.com/teslamotors/vehicle-command) '
                                                                   'proxy. This will automatically sign the '
                                                                   'configuration using the configured private '
                                                                   'key and forward the request to this '
                                                                   'endpoint.\n'
                                                                   '\n'
                                                                   'If using this endpoint directly, the JWS '
                                                                   'token must be crafted using a Schnorr '
                                                                   'signatures algorithm using [NIST '
                                                                   'P-256](https://csrc.nist.gov/csrc/media/events/workshop-on-elliptic-curve-cryptography-standards/documents/papers/session6-adalier-mehmet.pdf) '
                                                                   'and SHA-256.\n'
                                                                   '\n'
                                                                   'A vehicle share with '
                                                                   'granular_access.hide_private set to true '
                                                                   'cannot include location fields, even if '
                                                                   'vehicle_location was granted. See '
                                                                   '[fleet_telemetry_config '
                                                                   'create](#fleet-telemetry-config-create).\n'
                                                                   '\n'
                                                                   'VINs may be rejected for a few '
                                                                   'reasons:missing_key: The virtual key has not '
                                                                   'been added to the vehicle. [Distributing a '
                                                                   'public '
                                                                   'key](https://github.com/teslamotors/vehicle-command?tab=readme-ov-file#distributing-your-public-key).unsupported_hardware: '
                                                                   'Pre-2021 Model S and X are not '
                                                                   'supported.unsupported_firmware: Vehicles '
                                                                   'running firmware version earlier than '
                                                                   '2024.26.',
                                        'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                                        'source_group': 'vehicle-endpoints',
                                        'user_facing': False,
                                        'enabled': True,
                                        'token_type': 'user',
                                        'success_rule': 'http_2xx',
                                        'response_format': 'json',
                                        'internal_only': True},
 'vehicle_fleet_status': {'id': 'vehicle_fleet_status',
                          'official_name': 'fleet_status',
                          'method': 'POST',
                          'path': '/api/1/vehicles/fleet_status',
                          'category': 'query',
                          'domain': 'vehicle',
                          'parameters': {'type': 'object',
                                         'properties': {'vins': {'type': 'array',
                                                                 'example': ['vin1'],
                                                                 'description': 'Vehicle Identification Number '
                                                                                '(VIN)列表',
                                                                 'items': {'type': 'string'}}},
                                         'required': ['vins'],
                                         'additionalProperties': False},
                          'parameter_locations': {'vins': 'body'},
                          'scopes': ['vehicle_device_data'],
                          'transport': 'rest',
                          'requires_confirmation': False,
                          'description_zh': '批量查询车辆配对和遥测兼容状态',
                          'examples_zh': ['检查这些车辆是否完成应用公钥配对'],
                          'limitations': ['提供用于确定车辆状态与应用程序相关信息的必要信息。\n'
                                          '\n'
                                          '* vehicle_command_protocol_required：车辆是否需要使用 [Vehicle Command '
                                          'Protocol](https://github.com/teslamotors/vehicle-command/)（车辆命令协议）。\n'
                                          '* '
                                          'safety_screen_streaming_toggle_enabled：用户是否在“安全”界面中启用了“允许第三方应用数据流”开关。此选项仅适用于配备 '
                                          'Intel 车载计算机的旧款 Model S 和 Model X 车型。\n'
                                          '* firmware_version：车辆的固件版本。\n'
                                          '* fleet_telemetry_version：车辆上运行的车队遥测客户端的版本。该版本用于识别客户端的功能。\n'
                                          '* total_number_of_keys：车辆上的钥匙数量。最多支持 20 把钥匙。\n'
                                          '* discounted_device_data：车辆是否符合调用优惠版 vehicle_data 接口的条件。此功能仅在使用一个 VIN '
                                          '调用该接口时可用。'],
                          'official_description_en': "Provides information necessary to determine a vehicle's "
                                                     'state as it pertains to the application.\n'
                                                     '\n'
                                                     '- vehicle_command_protocol_required: If the vehicle '
                                                     'requires the [Vehicle Command '
                                                     'Protocol](https://github.com/teslamotors/vehicle-command/).\n'
                                                     '- safety_screen_streaming_toggle_enabled: If the user has '
                                                     'toggled the Allow Third-Party App Data Streaming toggle in '
                                                     'the Safety screen. This option is only available on older '
                                                     'Model S and Model X vehicles with Intel based car '
                                                     'computers.\n'
                                                     '- firmware_version: The firmware version of the vehicle.\n'
                                                     '- fleet_telemetry_version: The version of the fleet '
                                                     'telemetry client running on the vehicle. This is used to '
                                                     'identify client capabilities.\n'
                                                     '- total_number_of_keys: The number of keys on the vehicle. '
                                                     'A maximum of 20 keys are supported.\n'
                                                     '- discounted_device_data: If the vehicle qualifies for '
                                                     'discounted vehicle_data calls. This is only available when '
                                                     'the endpoint is called with one VIN.',
                          'source_url': 'https://developer.tesla.com/docs/fleet-api/endpoints/vehicle-endpoints',
                          'source_group': 'vehicle-endpoints',
                          'user_facing': True,
                          'enabled': True,
                          'token_type': 'user',
                          'success_rule': 'http_2xx',
                          'response_format': 'json'}}


def get_endpoint(endpoint_id: str) -> dict[str, Any]:
    """Return a copy; callers cannot mutate the registry through a lookup."""
    return deepcopy(FLEET_ENDPOINTS[endpoint_id.removeprefix("fleet_")])


def list_endpoints(*, category: str | None = None, user_facing: bool = True) -> list[dict[str, Any]]:
    """List enabled public tools, or the complete official inventory when False."""
    return [deepcopy(item) for item in FLEET_ENDPOINTS.values()
            if (not user_facing or (item["enabled"] and item["user_facing"]))
            and (category is None or item["category"] == category)]


def build_tool_definitions(*, category: str | None = None) -> list[dict[str, Any]]:
    """Build OpenAI-style function definitions; the router adds confirmation."""
    tools = []
    for item in list_endpoints(category=category):
        description = item["description_zh"] + "。示例：" + "；".join(item["examples_zh"]) + "。"
        if item["requires_confirmation"]:
            description += "执行前必须复述具体操作并取得用户明确确认，由会话确认机制保存并执行原参数。"
        if item["limitations"]:
            description += " 限制：" + "；".join(item["limitations"])
        tools.append({"type": "function", "name": "fleet_" + item["id"],
                      "description": description, "parameters": deepcopy(item["parameters"])})
    return tools
