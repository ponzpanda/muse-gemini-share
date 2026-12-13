import { useCallback, useEffect, useState } from 'react';
import { Alert, Badge, Button, ButtonGroup, Card, Col, Row, Spinner, Table } from 'react-bootstrap';
import Section from './Section';
import { baseUrl } from '../Services/WebApi';

interface ProfileSectionStats {
	count?: number;
	sum_us?: number;
	mean_us?: number;
	min_us?: number;
	max_us?: number;
}

interface LiteProfileResponse {
	valid?: boolean;
	version?: number;
	input_mode?: string | number;
	boot_us?: number;
	send_anomaly_count?: number;
	loop_spike_count?: number;
	ring_count?: number;
	min_pulse_us?: number;
	min_pulse_hold_count?: number;
	sections?: Record<string, ProfileSectionStats>;
	sync_taps?: unknown[];
	anomalies?: unknown[];
}

const SECTION_LABELS: Array<{ key: string; label: string }> = [
	{ key: 'total', label: 'ループ全体 (total)' },
	{ key: 'scan', label: '入力スキャン (scan)' },
	{ key: 'usb_host', label: 'USBホスト処理 (usb_host)' },
	{ key: 'gamepad_proc', label: 'ゲームパッド処理 (gamepad_proc)' },
	{ key: 'addons_c0', label: 'アドオン Core0 (addons_c0)' },
	{ key: 'driver', label: 'ドライバ送信 (driver)' },
	{ key: 'send_wait', label: '送信待ち (send_wait)' },
	{ key: 'sof_phase', label: 'SOF位相 (sof_phase)' },
	{ key: 'host_addon', label: 'ホストアドオン (host_addon)' },
];

function formatMeanUs(stat?: ProfileSectionStats): string {
	if (!stat) return '-';
	if (typeof stat.mean_us === 'number') return stat.mean_us.toFixed(2);
	if (typeof stat.sum_us === 'number' && typeof stat.count === 'number' && stat.count > 0) {
		return (stat.sum_us / stat.count).toFixed(2);
	}
	return '-';
}

export default function LiteProfilePanel() {
	const [profile, setProfile] = useState<LiteProfileResponse | null>(null);
	const [loading, setLoading] = useState<boolean>(false);
	const [toggling, setToggling] = useState<boolean>(false);
	const [error, setError] = useState<string | null>(null);
	const [statusMsg, setStatusMsg] = useState<string | null>(null);

	const fetchProfile = useCallback(async () => {
		setLoading(true);
		setError(null);
		try {
			const res = await fetch(`${baseUrl}/api/liteProfile`, { cache: 'no-store' });
			if (!res.ok) {
				throw new Error(`HTTP ${res.status}`);
			}
			const data: LiteProfileResponse = await res.json();
			setProfile(data);
		} catch (e) {
			const msg = e instanceof Error ? e.message : String(e);
			setError(`計測API (/api/liteProfile) を取得できませんでした: ${msg}`);
		} finally {
			setLoading(false);
		}
	}, []);

	useEffect(() => {
		fetchProfile();
	}, [fetchProfile]);

	const handleToggleMinPulse = async (enable: boolean) => {
		setToggling(true);
		setStatusMsg(null);
		setError(null);
		try {
			const endpoint = enable ? '/api/liteMinPulseOn' : '/api/liteMinPulseOff';
			const res = await fetch(`${baseUrl}${endpoint}`, { cache: 'no-store' });
			if (!res.ok) {
				throw new Error(`HTTP ${res.status}`);
			}
			setStatusMsg(enable ? '最小パルス保持 (17ms) を ON にしました。' : '最小パルス保持を OFF にしました。');
			await fetchProfile();
		} catch (e) {
			const msg = e instanceof Error ? e.message : String(e);
			setError(`最小パルス保持の切替に失敗しました: ${msg}`);
		} finally {
			setToggling(false);
		}
	};

	const handleReset = async () => {
		if (!window.confirm('計測カウンタとリングバッファをリセットしますか？')) {
			return;
		}
		setToggling(true);
		setStatusMsg(null);
		setError(null);
		try {
			const res = await fetch(`${baseUrl}/api/liteProfileReset`, {
				cache: 'no-store',
			});
			if (!res.ok) {
				throw new Error(`HTTP ${res.status}`);
			}
			setStatusMsg('計測カウンタをリセットしました。');
			await fetchProfile();
		} catch (e) {
			const msg = e instanceof Error ? e.message : String(e);
			setError(`リセットに失敗しました: ${msg}`);
		} finally {
			setToggling(false);
		}
	};

	const handleDownloadJson = () => {
		if (!profile) return;
		const blob = new Blob([JSON.stringify(profile, null, 2)], { type: 'application/json' });
		const url = URL.createObjectURL(blob);
		const a = document.createElement('a');
		const ts = new Date().toISOString().replace(/[:.]/g, '-');
		a.href = url;
		a.download = `gp2040-lite-profile-${ts}.json`;
		document.body.appendChild(a);
		a.click();
		document.body.removeChild(a);
		URL.revokeObjectURL(url);
	};

	const isMinPulseOn = (profile?.min_pulse_us ?? 0) > 0;
	const uptimeSec = typeof profile?.boot_us === 'number' ? (profile.boot_us / 1_000_000).toFixed(1) : '-';

	return (
		<Section title="gp2040-lite 計測・実験パネル">
			<div className="d-flex flex-wrap gap-2 mb-3 align-items-center">
				<Button variant="primary" size="sm" onClick={fetchProfile} disabled={loading || toggling}>
					{loading ? <Spinner animation="border" size="sm" className="me-1" /> : null}
					計測データを更新
				</Button>
				<ButtonGroup size="sm">
					<Button
						variant={isMinPulseOn ? 'success' : 'outline-secondary'}
						onClick={() => handleToggleMinPulse(true)}
						disabled={loading || toggling}
					>
						最小パルス保持 17ms: ON
					</Button>
					<Button
						variant={!isMinPulseOn ? 'secondary' : 'outline-secondary'}
						onClick={() => handleToggleMinPulse(false)}
						disabled={loading || toggling}
					>
						OFF
					</Button>
				</ButtonGroup>
				<Button variant="outline-info" size="sm" onClick={handleDownloadJson} disabled={!profile}>
					JSONダウンロード
				</Button>
				<Button variant="outline-danger" size="sm" onClick={handleReset} disabled={loading || toggling}>
					リセット
				</Button>
			</div>

			{statusMsg && <Alert variant="success" className="py-2">{statusMsg}</Alert>}
			{error && <Alert variant="warning" className="py-2">{error}</Alert>}

			{profile && (
				<>
					<Row className="g-2 mb-3">
						<Col xs={6} md={3}>
							<Card className="h-100">
								<Card.Body className="py-2 px-3">
									<div className="small text-muted">稼働時間 / 入力モード</div>
									<div className="fw-bold">{uptimeSec} 秒 / {String(profile.input_mode ?? '-')}</div>
								</Card.Body>
							</Card>
						</Col>
						<Col xs={6} md={3}>
							<Card className="h-100">
								<Card.Body className="py-2 px-3">
									<div className="small text-muted">最小パルス保持</div>
									<div className="fw-bold">
										<Badge bg={isMinPulseOn ? 'success' : 'secondary'} className="me-1">
											{isMinPulseOn ? `${profile.min_pulse_us} us` : 'OFF'}
										</Badge>
										<span className="small">({profile.min_pulse_hold_count ?? 0} 回)</span>
									</div>
								</Card.Body>
							</Card>
						</Col>
						<Col xs={6} md={3}>
							<Card className="h-100">
								<Card.Body className="py-2 px-3">
									<div className="small text-muted">送信異常 / スパイク</div>
									<div className="fw-bold">
										{profile.send_anomaly_count ?? 0} / {profile.loop_spike_count ?? 0}
									</div>
								</Card.Body>
							</Card>
						</Col>
						<Col xs={6} md={3}>
							<Card className="h-100">
								<Card.Body className="py-2 px-3">
									<div className="small text-muted">記録イベント数</div>
									<div className="fw-bold">
										ring: {profile.ring_count ?? 0} / sync: {profile.sync_taps?.length ?? 0}
									</div>
								</Card.Body>
							</Card>
						</Col>
					</Row>

					{profile.sections && (
						<Table striped bordered hover size="sm" responsive className="mb-0">
							<thead>
								<tr>
									<th>計測区間</th>
									<th className="text-end">回数</th>
									<th className="text-end">平均 (us)</th>
									<th className="text-end">最大 (us)</th>
								</tr>
							</thead>
							<tbody>
								{SECTION_LABELS.map(({ key, label }) => {
									const stat = profile.sections?.[key];
									if (!stat) return null;
									return (
										<tr key={key}>
											<td>{label}</td>
											<td className="text-end">{stat.count?.toLocaleString() ?? '-'}</td>
											<td className="text-end">{formatMeanUs(stat)}</td>
											<td className="text-end">{stat.max_us ?? '-'}</td>
										</tr>
									);
								})}
							</tbody>
						</Table>
					)}
				</>
			)}
		</Section>
	);
}
