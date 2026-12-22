// Test-only OpenID provider for tests/test_oidc_real.py: panva/node-oidc-provider, one client, two accounts.
// Usage: node server.mjs <port> <hub redirect uri>. Never use for anything real.
import { generateKeyPairSync } from 'node:crypto';
import Provider from 'oidc-provider';

const [port, redirectUri] = process.argv.slice(2);
const accounts = {
  erin: { sub: 'erin', preferred_username: 'erin', client: 'acme', roles: ['analyst'] },
  max: { sub: 'max', preferred_username: 'max', client: 'globex', roles: ['viewer', 'admin'] },
};
const key = generateKeyPairSync('rsa', { modulusLength: 2048 }).privateKey.export({ format: 'jwk' });

const provider = new Provider(`http://127.0.0.1:${port}`, {
  clients: [{
    client_id: 'hub', client_secret: 'test-secret', redirect_uris: [redirectUri],
    response_types: ['code'], grant_types: ['authorization_code'],
    token_endpoint_auth_method: 'client_secret_post', id_token_signed_response_alg: 'RS256',
  }],
  jwks: { keys: [{ ...key, kid: 'test-1', alg: 'RS256', use: 'sig' }] },
  pkce: { required: () => true },
  claims: { openid: ['sub', 'client', 'roles'], profile: ['preferred_username'] },
  conformIdTokenClaims: false, // put the claims in the ID token, which is all the hub reads
  cookies: { keys: ['test-only-cookie-key'] },
  findAccount: (ctx, id) => accounts[id] && { accountId: id, claims: () => accounts[id] },
  features: { devInteractions: { enabled: true } },
});
provider.listen(Number(port), '127.0.0.1', () => console.log(`idp ready ${port}`));
