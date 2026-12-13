import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { Card, Col, ProgressBar, Row } from 'react-bootstrap';
import { NavLink } from 'react-router-dom';

import useSystemStats from '../Store/useSystemStats';
import Section from '../Components/Section';

const QUICK_LINKS = [
	{
		to: '/settings',
		title: 'メイン設定（入力モード・SOCD・デバウンス）',
		desc: 'プロファイル1＝XInput（PC用）／プロファイル2＝Generic HID（アーケード用）の切替、SOCDニュートラル、デバウンス時間を設定します。',
	},
	{
		to: '/pin-mapping',
		title: 'ボタン設定（ピン割り当て）',
		desc: '各ボタンのGPIOピン割り当てとプロファイル別の配置を確認・変更します。',
	},
	{
		to: '/lite-profile',
		title: '計測・実験（LiteProfile）',
		desc: 'ループ処理時間、最小パルス保持 (17ms) の切替、JSON取得を行います。',
	},
	{
		to: '/backup',
		title: 'バックアップ・復元',
		desc: '現在の設定をファイルへ保存、または保存済み設定から復元します。',
	},
];

export default function HomePage() {
	const { t } = useTranslation('');
	const {
		latestVersion,
		latestDownloadUrl,
		currentVersion,
		boardConfigProperties,
		memoryReport,
		stats,
		getSystemStats,
		loading,
	} = useSystemStats();

	useEffect(() => {
		getSystemStats();
	}, []);

	if (loading) {
		return (
			<div className="d-flex justify-content-center align-items-center loading">
				<div className="spinner-border" role="status">
					<span className="visually-hidden">{t('Common:loading-text')}</span>
				</div>
			</div>
		);
	}
	return (
		<div>
			<div className="cielo-page-header">
				<h1>ダッシュボード</h1>
			</div>

			<Section title="クイックナビゲーション">
				<Row className="g-3">
					{QUICK_LINKS.map((item) => (
						<Col key={item.to} xs={12} md={6}>
							<Card className="h-100">
								<Card.Body className="d-flex flex-column justify-content-between">
									<div>
										<Card.Title className="h6">{item.title}</Card.Title>
										<Card.Text className="small text-muted">{item.desc}</Card.Text>
									</div>
									<div>
										<NavLink to={item.to} className="btn btn-sm btn-outline-primary">
											開く
										</NavLink>
									</div>
								</Card.Body>
							</Card>
						</Col>
					))}
				</Row>
			</Section>

			<Section title={t('HomePage:system-stats-header-text')}>
				<div>
					<strong className="system-text">{t('HomePage:version-text')}</strong>
					<div className="system-text">{`${boardConfigProperties.label} (${boardConfigProperties.fileName}.uf2)`}</div>
					<div className="system-text">
						{t('HomePage:current-text', { version: currentVersion })}
					</div>
					<div className="system-text">
						{t('HomePage:latest-text', { version: latestVersion })}
					</div>
					{latestVersion &&
						currentVersion?.split('-').length == 1 &&
						currentVersion !== latestVersion && (
							<div className="mt-3 mb-3">
								<a
									target="_blank"
									rel="noreferrer"
									href={latestDownloadUrl}
									className="btn btn-primary"
								>
									{t('HomePage:get-update-text')}
								</a>
							</div>
						)}
					<div className="system-text">
						{t('HomePage:architecture-text', {
							architecture: stats.architecture,
						})}
					</div>
					<div className="system-text">
						{t('HomePage:build-type-text', { build: stats.buildType })}
					</div>
					<div className="system-text">
						{t('HomePage:build-text', { build: stats.build })}
					</div>

					<strong className="system-text">
						{t('HomePage:memory-header-text')}
					</strong>
					<div className="system-text">
						{t('HomePage:memory-flash-text')}: {memoryReport.usedFlash} /{' '}
						{memoryReport.totalFlash} ({memoryReport.percentageFlash}%)
					</div>
					<div className="system-text">
						{t('HomePage:memory-heap-text')}: {memoryReport.usedHeap} /{' '}
						{memoryReport.totalHeap} ({memoryReport.percentageHeap}%)
					</div>
					<div className="system-text">
						{t('HomePage:memory-static-allocations-text')}:{' '}
						{memoryReport.staticAllocs}
					</div>
					<div>
						{t('HomePage:memory-board-text')}: {memoryReport.physicalFlash}
					</div>

					<ProgressBar
						className="my-1 system-text w-50"
						now={memoryReport.percentageFlash}
						label={`${t('HomePage:memory-flash-text')} ${
							memoryReport.percentageFlash
						}%`}
					/>
					<ProgressBar
						className="my-1 system-text w-50"
						now={memoryReport.percentageHeap}
						label={`${t('HomePage:memory-heap-text')} ${
							memoryReport.percentageHeap
						}%`}
					/>
				</div>
			</Section>
		</div>
	);
}
