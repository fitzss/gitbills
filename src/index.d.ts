type Rec = Record<string, unknown>;
type Env = Record<string, string | undefined>;
type StrNull = string | null;
type NumNull = number | null;
type BytesIn = string | Uint8Array;
type SignOpt = {deterministic?: boolean};
type OrigOpt = {origin?: string};
type StrOrig = string | OrigOpt;
type RiskGrade = 'A' | 'B' | 'C' | 'D' | 'F';
type HookKind = 'pre-push' | 'pre-commit';
type BackingTier = 'credit' | 'portable_cover' | 'pow_htlc';
type ObsVerdict = 'proven' | 'tautological_test' | 'fix_failed';
type EcoKind = 'python' | 'javascript' | 'typescript' | 'rust' | 'go' | 'other';

export type Severity = 'critical' | 'high' | 'medium' | 'low' | 'info';
export type Verdict = 'ready' | 'review_recommended' | 'blocked_policy' | 'blocked_slop' | 'blocked_security' | 'empty_diff';
export interface Signal {source: 'security' | 'policy' | 'slop' | 'diff'; rule: string; detail: string; severity: Severity; path: StrNull; line: NumNull; remediation: string}
export interface PreflightReport {protocol: 'gitbills-preflight/1'; verdict: Verdict; ok: boolean; exit_code: 0 | 1; risk_grade: RiskGrade; risk_score: number; slop_score: number; rules_checked: number; files_changed: number; lines_added: number; lines_removed: number; signal_count: number; signals: Signal[]; slop_reasons: string[]; policy: {source: StrNull; found: boolean; rules: Rec; violations: string[]}; diff_sha256: string; repo: StrNull; pr_number: NumNull; receipt_url: StrNull; markdown_receipt: string; elapsed_ms: number}
export interface PreflightOptions {diff?: string; title?: string; body?: string; repo?: StrNull; prNumber?: NumNull; policy?: StrNull; policySource?: StrNull; policyPath?: StrNull; knownAiConfigRoots?: string[]; origin?: string; allowEmpty?: boolean; requireLinkedIssue?: boolean}

export class GitBillsError extends Error {code: string}
export const VERSION: string;
export const NPX_COMMAND: string;
export const UVX_COMMAND: string;
export const RULE_IDS: readonly string[];
export const POLICY_BLOCK: string;
export const HOOK_PROTOCOL: 'gitbills-hook/1';
export const HOOK_MARKER: '# gitbills-managed-hook/1';
export const HOOK_TYPES: readonly ['pre-push', 'pre-commit'];
export interface HookReport {protocol: 'gitbills-hook/1'; hook: HookKind; path: string; status: 'installed' | 'not_installed' | 'unmanaged_hook' | 'removed'}

export function evaluatePreflight(options: PreflightOptions): PreflightReport;
export function preflightCheckout(options?: {cwd?: string; base?: string | string[] | null; title?: string; body?: string; repo?: StrNull; prNumber?: NumNull; policyFile?: StrNull; noPolicy?: boolean; requireLinkedIssue?: boolean}): PreflightReport;
export function hasLinkedIssue(text: string): boolean;
export function detectControlCharArtifacts(parsed: Rec, options?: {title?: string; body?: string}): {found: boolean; locations: string[]; codes: string[]; detail: string};
export function formatPreflightTerminal(report: PreflightReport): string;
export function renderAgentRule(options?: {repo?: StrNull}): string;
export function parsePolicy(text: string): {found: boolean; heading_line: NumNull; rules: Rec; unrecognized: string[]};
export function parseVouchedTd(text: string): {vouched: string[]; denounced: string[]};
export function lookupVouchedTd(list: string | {vouched: string[]; denounced: string[]}, login: string): 'vouched' | 'denounced' | 'unlisted';
export function vouchCommand(sha: string, scout?: boolean): string;
export function parsePrRef(ref: string): {repo: string; number: number};
export function fetchTriage(repo: string, options?: {origin?: string; limit?: number}): Promise<Rec>;
export function fetchReceipt(repo: string, number: number, options?: OrigOpt): Promise<Rec>;
export function fetchStanding(login: string, options?: {origin?: string; githubApi?: string; token?: StrNull}): Promise<Rec>;
export function fetchRemotePolicy(repo: string, options?: {origin?: string; githubApi?: string; token?: StrNull}): Promise<{repo: string; source: string; text: StrNull; server: Rec | null}>;
export function proveCheckout(options: {cwd?: string; command?: string[]; shellCommand?: string; base?: string; head?: string; testFiles?: string[]; timeout?: number; repo?: string; env?: Env; alwaysRunPassAfter?: boolean; bugFix?: boolean; sandbox?: 'none' | 'bwrap' | 'auto'; roBinds?: string[]}): Promise<Rec>;
export function provePullRequest(options: Rec): Promise<Rec>;
export function classifyFailBeforeKind(exitCode: NumNull, excerpt?: string): 'behavior_or_assertion' | 'collection_or_symbol_missing' | null;
export function extractPytestConfigSection(rawText: string): string;
export function auditRunnerAndHooks(diffText: string, testPathSet?: Set<string> | null): {checked: string[]; findings: GuardFinding[]};
export function isZeroTestsOutput(excerpt: unknown, exitCode?: NumNull): boolean;
export function detectProveCommand(cwd?: string, env?: Env): {command: string; ecosystem: 'javascript' | 'rust' | 'go' | 'python'} | null;
export function renderHookScript(hook?: HookKind): string;
export function hookStatus(options?: {cwd?: string; hook?: HookKind; env?: Env}): HookReport;
export function installHook(options?: {cwd?: string; hook?: HookKind; force?: boolean; env?: Env}): HookReport;
export function uninstallHook(options?: {cwd?: string; hook?: HookKind; env?: Env}): HookReport;
export function formatHookTerminal(report: HookReport, action?: 'status' | 'install' | 'uninstall'): string;
export const IDENTITY_PROTOCOL: 'gitbills-id/1';
export const SIGNATURE_PROTOCOL: 'gitbills-sig/1';
export const GITHUB_BIND_PROTOCOL: 'gitbills-github-bind/1';
export const ENDORSE_PROTOCOL: 'valun-endorse/1';
export const CREDIT_PROTOCOL: 'gitbills-credit/1';
export const BILL_PROTOCOL: 'gitbills-bill/1';
export const BILL_POST_STATEMENT_PROTOCOL: 'gitbills-bill-post/1';
export const BILL_CLAIM_PROTOCOL: 'gitbills-bill-claim/1';
export const SCOUT_BILL_PROTOCOL: 'gitbills-scout-bill/1';
export const SCOUT_POST_STATEMENT_PROTOCOL: 'gitbills-scout-post/1';
export const HTLC_REVEAL_PROTOCOL: 'gitbills-htlc-reveal/1';
export const ATTESTATION_PROTOCOL: 'gitbills-attestation/1';
export const ATTESTATION_RISK_GRADES: readonly ['A', 'B', 'C', 'D', 'F'];
export const CLEARING_BATCH_PROTOCOL: 'gitbills-clearing-batch/1';
export const RESIDUAL_SETTLE_PROTOCOL: 'gitbills-residual-settle/1';
export const CLEARING_TICK_PROTOCOL: 'gitbills-clearing-tick/1';
export const PAR_SCORECARD_PROTOCOL: 'gitbills-par-scorecard/1';
export const WORKER_FEED_PROTOCOL: 'gitbills-worker-feed/1';
export const CHALLENGE_PROTOCOL: 'gitbills-challenge/1';
export const CHALLENGE_OUTCOMES: readonly ['corroborated', 'disputed'];
export const OBLIGATION_KINDS: readonly ['issue_bill', 'scout_bill', 'endorsement', 'verify_request'];
export const SANDBOX_MODES: readonly ['none', 'bwrap'];
export const SANDBOX_CLI_MODES: readonly ['none', 'bwrap', 'auto'];
export const OBSERVATION_PROTOCOL: 'gitbills-observation/1';
export const OBSERVATORY_PROTOCOL: 'gitbills-observatory/1';
export const VERIFY_REQUEST_PROTOCOL: 'gitbills-verify-request/1';
export const AGENT_ATTRIBUTIONS: readonly ['human', 'claude', 'codex', 'copilot', 'cursor', 'devin', 'sweep', 'hermes', 'bot_other', 'unknown'];
export const OBSERVATION_ECOSYSTEMS: readonly ['python', 'javascript', 'typescript', 'rust', 'go', 'other'];
export const HOUSE_PROTOCOL: 'gitbills-house/1';
export const HOUSE_ECOSYSTEMS: readonly ['python', 'javascript', 'typescript', 'rust', 'go', 'other'];
export const HOUSE_AGENT_RUNTIMES: readonly ['hermes', 'docker-node', 'claude-code', 'codex', 'github-action', 'custom'];
export const MAX_HOUSE_CAP_UNITS: 1000000000000;
export const MAX_HOUSE_TARGET_REPOS: 24;
export const DEFAULT_HOUSE_CAP_UNITS: 1000000;
export const OBSERVATION_SANDBOX_MODES: readonly ['bwrap-no-net', 'docker-no-net', 'worktree'];
export const OBSERVATION_VERDICTS: readonly ['proven', 'tautological_test', 'fix_failed'];
export const VERIFY_REQUEST_STATUSES: readonly ['open', 'fulfilled'];
export const RECIPROCITY_TIERS: readonly ['reciprocal_peer', 'cold_start'];
export const DEFAULT_VERIFY_REWARD_UNITS: 50000;
export const BILL_BACKING_TIERS: readonly ['credit', 'portable_cover', 'pow_htlc'];
export const BILL_STATUSES: readonly ['open', 'claimed_merged'];
export const SCOUT_BILL_STATUSES: readonly ['open', 'claimed_attested', 'claimed'];
export const ENDORSE_PURPOSES: readonly ['relay_bounty', 'vouch_pr', 'pay_peer', 'redeem_compute'];
export function blake2b256(...parts: Uint8Array[]): Uint8Array;
export function generateSecretKey(randomBytes?: (n: number) => Uint8Array): string;
export function derivePublicKey(secret: BytesIn): string;
export function isValidPublicKey(pubkey: BytesIn): boolean;
export function schnorrSign(message: BytesIn, secret: BytesIn, options?: {deterministic?: boolean; randomBytes?: (n: number) => Uint8Array; pubkey?: BytesIn | null}): string;
export function schnorrVerify(signature: BytesIn, message: BytesIn, pubkey: BytesIn): boolean;
export interface IdentityView {protocol: 'gitbills-id/1'; path: string; handle: string; pubkey: string; fingerprint: string; created_at: string; registered: boolean; participant_id: StrNull; network: StrNull; registered_origin: StrNull; github_login: StrNull; github_gist_id: StrNull}
export interface GithubBindingProof {protocol: 'gitbills-github-bind/1'; github_login: string; handle: string; pubkey: string; bound_at: string; signature: string}
export type GithubBindingVerifyResult = {protocol: 'gitbills-github-bind/1'; ok: true; github_login: string; handle: string; pubkey: string; bound_at: string} | {protocol: 'gitbills-github-bind/1'; ok: false; reason: string};
export function generateIdentity(options?: {handle?: StrNull; network?: StrNull; createdAt?: StrNull}): {protocol: 'gitbills-id/1'; handle: string; pubkey: string; secret_key: string; created_at: string; participant_id: null; network: StrNull; registered_origin: null};
export function initIdentity(options?: {handle?: StrNull; register?: boolean; force?: boolean; cwd?: string; env?: Env; identityFile?: StrNull; origin?: StrNull}): Promise<IdentityView>;
export function showIdentity(options?: {cwd?: string; env?: Env; identityFile?: StrNull}): IdentityView;
export function signIdentityMessage(message: string, options?: {cwd?: string; env?: Env; identityFile?: StrNull}): {protocol: 'gitbills-sig/1'; handle: string; pubkey: string; message_sha256: string; signature: string};
export function verifyIdentitySignature(pubkey: string, message: string, signature: string): {protocol: 'gitbills-sig/1'; valid: boolean; pubkey: string; message_sha256: string; signature: string};
export function githubBindStatement(fieldsOrLogin: Rec | string, handle?: string, pubkey?: string, boundAt?: string): string;
export function signGithubBinding(fields: Rec, secretKey?: BytesIn, signOptions?: SignOpt): GithubBindingProof;
export function verifyGithubBinding(proof: unknown): GithubBindingVerifyResult;
export function bindGithubIdentity(options: {login: string; gist?: StrNull; createGist?: boolean; post?: boolean; cwd?: string; env?: Env; identityFile?: StrNull; origin?: StrNull}): Promise<Rec>;
export function createEndorseChainId(): string;
export function endorseStatement(hop: Rec): string;
export function signEndorsementHop(fields: Rec, secretKey: BytesIn, signOptions?: SignOpt): Rec;
export function verifyEndorsementHop(hop: Rec, options?: {publicKey?: string; nowMs?: number}): boolean;
export function endorseHopDigest(hop: Rec): string;
export function verifyEndorsementChain(hops: unknown, options?: {nowMs?: number}): Rec;
export function fetchCredit(options?: {handle?: StrNull; origin?: string}): Promise<Rec>;
export interface BillPost {protocol: 'gitbills-bill/1'; network: string; bill_id: string; issuer_handle: string; issuer_pubkey: string; repo: string; issue_number: number; amount_units: number; backing_tier: BackingTier; payment_hash: string; title: string; created_at: string; expires_at: string; signature: string}
export interface BillClaim {protocol: 'gitbills-bill-claim/1'; network: string; bill_id: string; claimant_handle: string; claimant_pubkey: string; repo: string; pr_number: number; merge_commit_sha: string; claimed_at: string; signature: string}
export function createBillId(): string;
export function billPostStatement(bill: Rec): string;
export function signBillPost(fields: Rec, secretKey?: BytesIn, signOptions?: SignOpt): BillPost;
export function verifyBillPost(bill: unknown, options?: {nowMs?: NumNull}): Rec;
export function billClaimStatement(claim: Rec): string;
export function signBillClaim(fields: Rec, secretKey?: BytesIn, signOptions?: SignOpt): BillClaim;
export function verifyBillClaim(claim: unknown): Rec;
export function verifyBillPayload(payload: unknown, options?: {nowMs?: NumNull}): Rec;
export function postBill(bill: Rec, options?: OrigOpt): Promise<Rec>;
export function postBillClaim(claim: Rec, options?: OrigOpt): Promise<Rec>;
export function fetchBills(options?: {repo?: StrNull; status?: 'open' | 'claimed_merged' | null; origin?: string}): Promise<Rec>;
export interface ExecutionAttestation {protocol: 'gitbills-attestation/1'; network: string; attestation_id: string; attester_handle: string; attester_pubkey: string; repo: StrNull; pr_number: number; base_sha: string; head_sha: string; diff_sha256: string; test_files: string[]; test_files_sha256: string; test_command: string; command_sha256: string; fail_before_exit: number; pass_after_exit: 0; risk_grade: RiskGrade; created_at: string; signature: string}
export function createAttestationId(): string;
export function computeTestFilesSha256(testFiles: string[]): string;
export function computeCommandSha256(testCommand: string): string;
export function attestationStatement(att: Rec): string;
export function signAttestation(fields: Rec, secretKey?: BytesIn, signOptions?: SignOpt): ExecutionAttestation;
export function signProofAttestation(proofResult: Rec, identity: Rec | BytesIn, options?: {repo?: StrNull; pr_number?: number; prNumber?: number; network?: string; attestation_id?: string; attestationId?: string; created_at?: string; createdAt?: string; deterministic?: boolean}): ExecutionAttestation;
export function createAttestationFromProof(proofResult: Rec, identity: Rec | BytesIn, options?: Rec): ExecutionAttestation;
export function verifyAttestation(input: unknown): Rec;
export function formatAttestationTrailer(att: Rec): string;
export function parseAttestationTrailer(text: string): Rec | null;
export function postAttestation(att: Rec, options?: OrigOpt): Promise<Rec>;
export function fetchAttestations(options?: {repo?: StrNull; pr?: NumNull; attester?: StrNull; origin?: string}): Promise<Rec>;
export interface ScoutBillPost {protocol: 'gitbills-scout-bill/1'; network: string; scout_bill_id: string; issuer_handle: string; issuer_pubkey: string; repo: string; pr_number: number; target_head_sha: string; target_diff_sha256: string; amount_units: number; backing_tier: BackingTier; payment_hash: string; created_at: string; expires_at: string; signature: string}
export interface HtlcPreimageReveal {protocol: 'gitbills-htlc-reveal/1'; network: string; bill_id: string; revealer_handle: string; revealer_pubkey: string; payment_hash: string; preimage: string; revealed_at: string; signature: string}
export function createScoutBillId(): string;
export function scoutBillPostStatement(scoutBill: Rec): string;
export function signScoutBillPost(fields: Rec, secretKey?: BytesIn, signOptions?: SignOpt): ScoutBillPost;
export function verifyScoutBillPost(scoutBill: unknown, options?: {nowMs?: NumNull}): Rec;
export function verifyScoutBundle(bundle: {scout_bill?: unknown; attestation?: unknown}, options?: {nowMs?: NumNull}): Rec;
export function postScoutBill(scoutBill: Rec, options?: OrigOpt): Promise<Rec>;
export function claimScoutBill(payload: {scout_bill_id: string; attestation: unknown}, options?: OrigOpt): Promise<Rec>;
export function fetchScoutBills(options?: {repo?: StrNull; pr?: NumNull; status?: 'open' | 'claimed_attested' | 'claimed' | null; origin?: string}): Promise<Rec>;
export function htlcRevealStatement(reveal: Rec): string;
export function signHtlcReveal(fields: Rec, secretKey?: BytesIn, signOptions?: SignOpt): HtlcPreimageReveal;
export function verifyHtlcReveal(reveal: unknown): Rec;
export function postHtlcReveal(reveal: Rec, options?: OrigOpt): Promise<Rec>;
export interface ClearingObligation {obligation_id: string; kind: 'issue_bill' | 'scout_bill' | 'endorsement' | 'verify_request' | 'peer_review'; debtor_handle: string; creditor_handle: string; amount_units: number; ref: string}
export interface ClearingCycle {cycle_index: number; length: number; participants: string[]; bottleneck_units: number; gross_extinguished_units: number}
export interface ClearingResidual {debtor_handle: string; creditor_handle: string; amount_units: number}
export interface ClearingBatch {protocol: 'gitbills-clearing-batch/1'; network: string; obligation_count: number; participant_count: number; cycle_count: number; residual_count: number; gross_obligations_units: number; bilateral_extinguished_units: number; multilateral_cycle_extinguished_units: number; total_extinguished_units: number; net_residual_units: number; clearing_efficiency_bps: number; obligations: ClearingObligation[]; cycles: ClearingCycle[]; residuals: ClearingResidual[]; batch_sha256: string}
export function solveMultilateralClearing(obligations: ClearingObligation[], options?: {network?: string}): ClearingBatch;
export function verifyClearingBatch(batch: unknown): Rec;
export function fetchClearing(options?: OrigOpt): Promise<Rec>;
export interface ResidualSettlement {protocol: 'gitbills-residual-settle/1'; network: string; residual_id: string; batch_sha256: string; debtor_handle: string; payer_handle: string; payer_pubkey: string; creditor_handle: string; amount_units: number; payment_hash: string; preimage: string; settled_at: string; signature: string}
export function createResidualId(): string;
export function residualSettleStatement(rec: Rec): string;
export function createResidualSettlement(fields: Rec, secretKey?: unknown, signOptions?: SignOpt): ResidualSettlement;
export function verifyResidualSettlement(rec: unknown): Rec;
export function postResidualSettlement(rec: Rec, options?: OrigOpt): Promise<Rec>;
export function fetchResidualSettlements(options?: {batchSha256?: StrNull; origin?: string}): Promise<Rec>;
export function normalizeClearingTick(root: unknown, options?: {origin?: string; network?: StrNull}): Rec;
export function tickClearing(options?: {network?: StrNull; origin?: string}): Promise<Rec>;
export function formatClearingTickTerminal(tick: Rec): string;
export function normalizeParScorecard(root: unknown, options?: {origin?: string; handle?: StrNull}): Rec;
export function fetchParScorecard(options?: {handle?: StrNull; origin?: string}): Promise<Rec>;
export function formatParScorecardTerminal(view: Rec): string;
export interface ExecutionChallenge {protocol: 'gitbills-challenge/1'; network: string; challenge_id: string; target_attestation_id: string; repo: StrNull; challenger_handle: string; challenger_pubkey: string; base_sha: string; head_sha: string; observed_diff_sha256: string; command_sha256: string; observed_fail_before_exit: number; observed_pass_after_exit: number; outcome: 'corroborated' | 'disputed'; created_at: string; signature: string}
export function createChallengeId(): string;
export function classifyChallengeOutcome(fields: Rec): 'corroborated' | 'disputed';
export function challengeStatement(ch: Rec): string;
export function createChallenge(fields: Rec, secretKey?: unknown, signOptions?: SignOpt): ExecutionChallenge;
export function verifyChallenge(ch: unknown, options?: {targetDiffSha256?: StrNull; targetAttestation?: Rec | null}): Rec;
export function postChallenge(ch: Rec, options?: OrigOpt): Promise<Rec>;
export function runChallenge(options: Rec): Promise<Rec>;
export function fetchChallenges(options?: {attestationId?: StrNull; repo?: StrNull; outcome?: 'corroborated' | 'disputed' | null; origin?: string}): Promise<Rec>;
export function discoverScoutBills(options?: {repo?: StrNull; limit?: number; identityFile?: StrNull; origin?: string}): Promise<Rec>;
export function verifyScoutClaimReady(bundle: {scout_bill?: unknown; attestation?: unknown}, options?: {nowMs?: NumNull}): Rec;
export function runScoutMiner(options: Rec): Promise<Rec>;
export function normalizeWorkerFeed(root: unknown, options?: Rec): Rec;
export function fetchWorkerFeed(options?: {viewer?: StrNull; repo?: StrNull; limit?: number; identityFile?: StrNull; cwd?: string; env?: Env; origin?: string}): Promise<Rec>;
export function loadRepoCommandMap(options?: {repoMapFile?: StrNull; repo?: StrNull; repoDir?: StrNull; testCmd?: StrNull; base?: StrNull; testFiles?: string[] | null; timeout?: number; cwd?: string}): Record<string, {repo: string; repo_dir: string; test_cmd: string; base: StrNull; test_files: string[] | null; timeout: number}>;
export function runWorkerTick(options?: Rec): Promise<Rec>;
export function runWorkerLoop(options?: Rec): Promise<Rec>;
export function runNode(options?: Rec): Promise<Rec>;
export function formatWorkerFeedTerminal(feed: Rec): string;
export function formatWorkerRunTerminal(report: Rec): string;
export function formatNodeRunTerminal(report: Rec): string;
export function findBwrapExecutable(env?: Env): StrNull;
export function hasBwrapSandbox(env?: Env): boolean;
export function validateRoBinds(roBinds?: string[]): string[];
export function resolveSandboxMode(sandbox?: 'none' | 'bwrap' | 'auto', env?: Env): 'none' | 'bwrap';
export function wrapBwrapCommand(argv: string[], options: {worktreeDir: string; chdir?: StrNull; roBinds?: string[]; extraPathDirs?: string[]; envVars?: Record<string, string>; bwrapPath?: StrNull; env?: Env}): string[];
export interface ExecutionObservation {protocol: 'gitbills-observation/1'; network: string; observation_id: string; observer_handle: string; observer_pubkey: string; repo: StrNull; pr_number: number; base_sha: string; head_sha: string; diff_sha256: string; test_files: string[]; test_files_sha256: string; test_command: string; command_sha256: string; sandbox_mode: 'bwrap-no-net' | 'docker-no-net' | 'worktree'; verdict: ObsVerdict; fail_before_exit: number; pass_after_exit: number; risk_grade: RiskGrade; created_at: string; signature: string; agent_attribution?: 'human' | 'claude' | 'codex' | 'copilot' | 'cursor' | 'devin' | 'sweep' | 'hermes' | 'bot_other' | 'unknown'; ecosystem?: EcoKind; house_handle?: string}
export interface FederatedHouse {protocol: 'gitbills-house/1'; network: string; house_id: string; house_handle: string; operator_pubkey: string; display_name: string; focus_ecosystems: EcoKind[]; target_repos: string[]; max_credit_cap_units: number; min_quorum: 1 | 2; require_kernel_sandbox: boolean; created_at: string; signature: string; description?: string; homepage_url?: string; operator_github_login?: string; agent_runtime?: 'hermes' | 'docker-node' | 'claude-code' | 'codex' | 'github-action' | 'custom'; node_count?: number}
export interface VerifyRequest {protocol: 'gitbills-verify-request/1'; network: string; request_id: string; requester_handle: string; requester_pubkey: string; repo: string; pr_number: number; target_head_sha: string; target_diff_sha256: string; reward_units: number; created_at: string; expires_at: string; signature: string}
export function createObservationId(): string;
export function observationStatement(obs: Rec): string;
export function signObservation(fields: Rec, secretKey?: unknown, signOptions?: SignOpt): ExecutionObservation;
export function createObservationFromProof(proofResult: Rec, identity: unknown, options?: Rec): ExecutionObservation;
export function verifyObservation(input: unknown): Rec;
export function postObservation(obs: Rec, options?: StrOrig): Promise<Rec>;
export function fetchObservations(options?: {repo?: StrNull; pr?: NumNull; verdict?: ObsVerdict | null; observer?: StrNull; agent?: StrNull; ecosystem?: StrNull; house?: StrNull; limit?: number; origin?: string}): Promise<Rec>;
export function fetchObservatory(options?: {verdict?: ObsVerdict | null; repo?: StrNull; agent?: StrNull; ecosystem?: StrNull; house?: StrNull; limit?: number; origin?: string}): Promise<Rec>;
export function createHouseId(): string;
export function houseStatement(house: Rec): string;
export function createHouse(fields: Rec, identity?: unknown, signOptions?: SignOpt): FederatedHouse;
export function signHouse(fields: Rec, identity?: unknown, signOptions?: SignOpt): FederatedHouse;
export function verifyHouse(input: unknown, options?: {nowMs?: NumNull}): Rec;
export function postHouse(house: Rec, options?: StrOrig): Promise<Rec>;
export function fetchHouses(options?: {ecosystem?: StrNull; handle?: StrNull; limit?: number; origin?: string}): Promise<Rec>;
export function formatHouseRegisterTerminal(result: Rec): string;
export function formatHouseListTerminal(result: Rec): string;
export function formatHouseVerifyTerminal(result: Rec): string;
export function createVerifyRequestId(): string;
export function verifyRequestStatement(req: Rec): string;
export function createVerifyRequest(fields: Rec, identity?: unknown, signOptions?: SignOpt): VerifyRequest;
export function verifyVerifyRequest(input: unknown, options?: {nowMs?: NumNull}): Rec;
export function verifyRequestToObligation(req: Rec): ClearingObligation | null;
export function collectVerifyRequestObligations(requests: Rec[]): ClearingObligation[];
export function postVerifyRequest(req: Rec, options?: StrOrig): Promise<Rec>;
export function fetchVerifyRequests(options?: {status?: 'open' | 'fulfilled' | null; repo?: StrNull; requester?: StrNull; limit?: number; origin?: string}): Promise<Rec>;
export interface ReviewFinding {severity: Severity; code: string; summary: string; file?: string; line?: number}
export interface ReviewRequest {protocol: 'gitbills-review-request/1'; network: string; review_request_id: string; requester_handle: string; requester_pubkey: string; repo: string; pr_number: number; target_head_sha: string; diff_sha256: string; reward_units: number; created_at: string; expires_at: string; signature: string; title?: string; diff_excerpt?: string; focus?: string[]; sponsor_house?: string; credit_tier?: 'sovereign' | 'starter_grant'}
export interface PeerReview {protocol: 'gitbills-review/1'; network: string; review_id: string; review_request_id: string; reviewer_handle: string; reviewer_pubkey: string; repo: string; pr_number: number; diff_sha256: string; verdict: 'approve' | 'changes_requested' | 'block'; findings: ReviewFinding[]; findings_sha256: string; created_at: string; signature: string; summary?: string; risk_grade?: RiskGrade; slop_score?: number}
export function createReviewRequestId(): string;
export function createPeerReviewId(): string;
export function createReviewId(): string;
export function boundDiffExcerpt(raw: string, maxBytes?: number): string;
export function normalizeReviewFocus(raw?: string | string[] | null): string[];
export function normalizeFindings(findings: Rec[], options?: {maxFindings?: number}): ReviewFinding[];
export function computeFindingsSha256(findings: Rec[]): string;
export function runAdversarialDiffReview(options: {diff: string; title?: string; body?: string; focus?: string | string[] | null; requireLinkedIssue?: boolean}): Rec;
export function reviewRequestStatement(req: Rec): string;
export function createReviewRequest(fields: Rec, identity?: unknown, signOptions?: SignOpt): ReviewRequest;
export function signReviewRequest(fields: Rec, identity?: unknown, signOptions?: SignOpt): ReviewRequest;
export function verifyReviewRequest(input: unknown, options?: {nowMs?: NumNull}): Rec;
export function peerReviewStatement(rev: Rec): string;
export function reviewStatement(rev: Rec): string;
export function createPeerReview(fields: Rec, identity?: unknown, signOptions?: SignOpt): PeerReview;
export function signPeerReview(fields: Rec, identity?: unknown, signOptions?: SignOpt): PeerReview;
export function verifyPeerReview(input: unknown, options?: {reviewRequest?: Rec; requesterHandle?: StrNull; requesterPubkey?: StrNull}): Rec;
export function verifyReviewPayload(input: unknown, options?: Rec): Rec;
export function reviewRequestToObligation(req: Rec): ClearingObligation | null;
export function collectReviewRequestObligations(requests: Rec[]): ClearingObligation[];
export function compareReviewRequests(a: Rec, b: Rec): number;
export function postReviewRequest(req: Rec, options?: StrOrig): Promise<Rec>;
export function normalizeReviewRequests(root: unknown, options?: Rec): Rec;
export function fetchReviewRequests(options?: {status?: 'open' | 'fulfilled' | null; repo?: StrNull; requester?: StrNull; limit?: number; origin?: string}): Promise<Rec>;
export function postPeerReview(review: Rec, options?: StrOrig): Promise<Rec>;
export function normalizePeerReviews(root: unknown, options?: Rec): Rec;
export function fetchPeerReviews(options?: {reviewRequestId?: StrNull; reviewer?: StrNull; verdict?: 'approve' | 'changes_requested' | 'block' | null; limit?: number; origin?: string}): Promise<Rec>;
export function formatReviewRequestPostTerminal(result: Rec): string;
export function formatReviewRequestListTerminal(view: Rec): string;
export function formatPeerReviewSubmitTerminal(result: Rec): string;
export function formatPeerReviewListTerminal(view: Rec): string;
export function formatReviewVerifyTerminal(res: Rec): string;
export const INIT_PROTOCOL: 'gitbills-init/1';
export const INIT_MCP_URL: 'https://gitbills.com/mcp';
export const INIT_CHECKOUT_ACTION_REF: string;
export const INIT_DEFAULT_ACTION_SHA: string;
export const INIT_DEFAULT_ACTION_LABEL: string;
export interface InitFileSpec {path: string; content: string}
export interface InitFileResult {path: string; status: 'would_create' | 'would_overwrite' | 'exists_skipped' | 'created' | 'overwritten'; bytes: number}
export interface InitReport {protocol: 'gitbills-init/1'; version: string; repo: string; private_repo: boolean; publish_proof: boolean; write: boolean; action_sha: string; mcp_url: string; readme_badge_markdown: string; files: InitFileResult[]}
export function cleanInitRepoSlug(raw: unknown): StrNull;
export function cleanInitActionSha(raw: unknown): string;
export function detectRepoSlugFromGitConfig(cwd: string): StrNull;
export function buildInitFiles(options?: {repo?: string; privateRepo?: boolean; publishProof?: boolean; actionSha?: string; all?: boolean; mcp?: boolean; agentsMd?: boolean; prTemplate?: boolean}): InitFileSpec[];
export function initRepository(options?: {cwd?: string; repo?: StrNull; privateRepo?: boolean; publishProof?: boolean; write?: boolean; force?: boolean; actionSha?: StrNull; all?: boolean; mcp?: boolean; agentsMd?: boolean; prTemplate?: boolean}): InitReport;
export function formatInitTerminal(result: InitReport): string;
export function formatInitMarkdown(result: InitReport): string;
export const PATCH_PROOF_PROTOCOL: 'gitbills-patch-proof/1';
export const MAX_PATCH_DIFF_BYTES: 65536;
export interface PatchProofReport {protocol: 'gitbills-patch-proof/1'; ok: true; proof_id: string; status: string; verdict: string; repo: string; base_sha: StrNull; diff_sha256: string; test_command: StrNull; bill_id: StrNull; wait_seconds: number; sandbox_mode: StrNull; fail_before_exit: NumNull; pass_after_exit: NumNull; observation_id: StrNull; proof_url: string; poll_url: StrNull; markdown_receipt: string}
export function provePatch(options: {repo: string; diff: string; baseSha?: StrNull; testCommand?: StrNull; billId?: StrNull; waitSeconds?: number; origin?: string; request?: (url: string, opts?: Rec) => Promise<Rec>; fetchImpl?: typeof fetch}): Promise<PatchProofReport>;
export function normalizePatchProof(json: unknown, options: Rec): PatchProofReport;
export function formatPatchProofTerminal(report: PatchProofReport): string;
export function formatPatchProofMarkdown(report: PatchProofReport): string;
export const GUARD_PROTOCOL: 'gitbills-guard/1';
export const GUARD_HOOK_MARKER: '# gitbills-managed-guard-hook/1';
export const GUARD_AGENTS_START: '<!-- gitbills-guard:start -->';
export const GUARD_AGENTS_END: '<!-- gitbills-guard:end -->';
export interface GuardFinding {path: string; rule: 'test_skip_injected' | 'assertion_deletion' | 'vacuous_assertion' | 'runner_config_tampering' | 'pytest_hook_tampering'; line: NumNull; detail: string}
export interface GuardAuditResult {tampering_detected: boolean; test_files_checked: string[]; findings: GuardFinding[]}
export function buildGuardCommand(sub?: string): string;
export function renderGuardHookScript(hook?: HookKind, options?: {strict?: boolean}): string;
export function renderClaudeGuardSkill(): string;
export function renderCursorGuardRule(): string;
export function renderAgentsGuardBlock(): string;
export function auditTestIntegrity(diffText: string): GuardAuditResult;
export function inspectClaudeHookCommand(payload: unknown): {trigger: boolean; intent: StrNull};
export function installGuard(options?: Rec): Rec;
export function uninstallGuard(options?: Rec): Rec;
export function guardStatus(options?: Rec): Rec;
export function runGuardCheck(options?: Rec): Promise<Rec>;
export function formatGuardTerminal(report: Rec): string;
export function formatGuardMarkdown(report: Rec): string;
export type McpToolset = 'core' | 'full';
export const MCP_VERSIONS: readonly string[];
export const MCP_TOOLSETS: readonly ['core', 'full'];
export const MCP_CORE_TOOL_NAMES: readonly ['gitbills_preflight', 'gitbills_triage', 'gitbills_standing', 'gitbills_list_bounties', 'gitbills_prove'];
export const MCP_TOOLS: Rec[];
export const MCP_CORE_TOOLS: readonly Rec[];
export function resolveMcpTools(toolset?: McpToolset | StrNull): readonly Rec[];
export function handleMcpMessage(message: unknown, options?: {env?: Env; fetchImpl?: typeof fetch; toolset?: McpToolset | null}): Promise<Rec | null>;
export function main(argv: string[], io?: Rec): Promise<number>;
export function serveMcp(options?: {input?: AsyncIterable<Uint8Array>; output?: {write(s: string): unknown}; env?: Env; fetchImpl?: typeof fetch; toolset?: McpToolset | null}): Promise<number>;
