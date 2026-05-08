// static/app.js

document.addEventListener('DOMContentLoaded', () => {
  // --- Element References ---
  const clusterSelect = document.getElementById('cluster-select');
  const investigateBtn = document.getElementById('investigate-btn');
  const loader = document.getElementById('loader');
  const resultsArea = document.getElementById('results-area');
  
  // KPI Elements
  const kpiRiskScore = document.getElementById('kpi-risk-score');
  const kpiAction = document.getElementById('kpi-action');
  const kpiVolume = document.getElementById('kpi-volume');
  const kpiAccounts = document.getElementById('kpi-accounts');
  
  // Detailed Areas
  const networkGraphEl = document.getElementById('network-graph');
  const reasoningText = document.getElementById('reasoning-text');
  const redFlagsList = document.getElementById('red-flags-list');
  const activityLogList = document.getElementById('activity-log-list');
  const reportSection = document.getElementById('report-section');
  const sarDraftContent = document.getElementById('sar-draft-content');
  const copySarBtn = document.getElementById('copy-sar-btn');
  const sendEmailBtn = document.getElementById('send-email-btn');
  const deleteReportBtn = document.getElementById('delete-report-btn');

  let tomSelect;
  let network;
  let currentInvestigationResult = null;

  const API_BASE = 'http://127.0.0.1:8000/api/v1';

  // --- Initialization ---
  fetch(`${API_BASE}/clusters`)
    .then(response => {
      if (!response.ok) throw new Error('Network response was not ok');
      return response.json();
    })
    .then(clusters => {
      // Map internal cluster IDs to friendly company names for investigators
      const clusterNames = {
        'CLUSTER_A': 'Meridian Capital Holdings',
        'CLUSTER_B': 'Vantage Offshore Partners',
        'CLUSTER_C': 'NexaBridge Financial',
        'CLUSTER_D': 'GlobalTrade Import Co.',
        'CLUSTER_E': 'Silverline Retail Group',
        'CLUSTER_F': 'Apex Commercial Ventures',
      };

      const options = clusters.map(c => ({
        value: c.cluster_id,
        text: clusterNames[c.cluster_id] || c.cluster_id
      }));
      
      tomSelect = new TomSelect(clusterSelect, {
        options: options,
        valueField: 'value',
        labelField: 'text',
        searchField: 'text',
        placeholder: "Select a company to investigate...",
        render: {
          option: function(data, escape) {
            return `<div><span class="title">${escape(data.text)}</span></div>`;
          },
          item: function(data, escape) {
            return `<div>${escape(data.text)}</div>`;
          }
        }
      });

      tomSelect.on('change', (value) => {
        investigateBtn.disabled = !value;
      });
    })
    .catch(error => {
      console.error('Error fetching segments:', error);
      alert('Could not load customer segments. Ensure the backend is running and API is accessible.');
    });

  // --- Event Listeners ---
  investigateBtn.addEventListener('click', runInvestigation);
  copySarBtn.addEventListener('click', copySarToClipboard);
  if (sendEmailBtn) sendEmailBtn.addEventListener('click', sendManualEmail);
  if (deleteReportBtn) deleteReportBtn.addEventListener('click', deleteReport);

  // --- Core Functions ---
  async function runInvestigation() {
    const clusterId = tomSelect.getValue();
    if (!clusterId) return;

    // Reset UI
    loader.classList.remove('hidden');
    resultsArea.classList.add('hidden');
    reportSection.classList.add('hidden');
    currentInvestigationResult = null;
    
    if (network) {
      network.destroy();
      networkGraphEl.innerHTML = '';
    }

    try {
      const response = await fetch(`${API_BASE}/investigate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cluster_id: clusterId })
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || 'Assessment failed');
      }

      const results = await response.json();
      currentInvestigationResult = results;
      updateUI(results);

    } catch (error) {
      console.error('Assessment error:', error);
      alert(`An error occurred: ${error.message}`);
    } finally {
      loader.classList.add('hidden');
    }
  }

  function updateUI(data) {
    const isEscalate = data.decision === 'escalate';
    const riskScore = Math.round(data.risk_score);

    // Populate KPIs
    let badgeClass = riskScore > 85 ? 'badge-danger' : riskScore > 60 ? 'badge-warning' : 'badge-success';
    kpiRiskScore.innerHTML = `<span class="badge ${badgeClass}">${riskScore} / 100</span>`;
    
    kpiAction.innerHTML = isEscalate 
      ? `<span class="badge badge-danger">Manual Review</span>` 
      : `<span class="badge badge-success">Dismiss</span>`;
      
    kpiVolume.textContent = `$${data.graph_features.total_volume_usd.toLocaleString()}`;
    kpiAccounts.textContent = data.graph_features.node_count;

    // Detailed Areas
    reasoningText.textContent = data.reasoning || 'Assessment completed successfully. No critical anomalies flagged.';
    
    redFlagsList.className = "list-group " + (data.typology_hints && data.typology_hints.length > 0 ? "danger-list" : "");
    populateList(redFlagsList, data.typology_hints, 'No specific warning signs detected in this activity.');

    const cleanLogs = data.audit_log.map(log => {
        let msg = log.replace(/_/g, ' ');
        msg = msg.replace('ingest node', 'Data Extracted');
        msg = msg.replace('pii guard node', 'Privacy Scrub');
        msg = msg.replace('graph analysis node', 'Network Analysis Complete');
        msg = msg.replace('llm reason node', 'AI Assessment Generated');
        msg = msg.replace('sar generator node', 'Report Drafted');
        return msg;
    });
    populateList(activityLogList, cleanLogs, 'No timeline available.');

    if (isEscalate && data.sar_draft) {
      reportSection.classList.remove('hidden');
      let reportText = data.sar_draft;
      reportText = reportText.replace(/Suspicious Activity Report/gi, 'Detailed Risk Assessment Report');
      reportText = reportText.replace(/SAR/g, 'Risk Report');
      sarDraftContent.textContent = reportText;
    }

    resultsArea.classList.remove('hidden');
    
    // Render the graph slightly delayed to ensure DOM container size is computed
    setTimeout(() => {
        renderNetwork(data.cluster_id);
    }, 100);
  }
  
  async function renderNetwork(clusterId) {
      try {
          const response = await fetch(`${API_BASE}/clusters/${clusterId}`);
          const data = await response.json();
          const transactions = data.transactions;

          const nodes = new vis.DataSet();
          const edges = new vis.DataSet();
          const accounts = new Set();

          transactions.forEach(tx => {
              accounts.add(tx.from_account);
              accounts.add(tx.to_account);
              edges.add({
                  from: tx.from_account,
                  to: tx.to_account,
                  arrows: 'to',
                  label: `$${tx.amount_usd.toLocaleString()}`,
                  title: `Amount: $${tx.amount_usd}\nMethod: ${tx.channel}\nTime: ${tx.timestamp}`,
                  value: tx.amount_usd
              });
          });

          accounts.forEach(account => {
              const accountId = account.replace('ACCT-', '');
              nodes.add({
                  id: account,
                  label: `Account\n${accountId}`
              });
          });

          const container = networkGraphEl;
          container.innerHTML = ''; 
          const graphData = { nodes, edges };
          const options = {
              nodes: {
                  shape: 'dot',
                  size: 16,
                  font: { color: '#1e293b', face: 'Inter', size: 12, bold: true },
                  borderWidth: 2,
                  color: {
                      border: '#94a3b8',
                      background: '#ffffff',
                      highlight: { border: '#2563eb', background: '#eff6ff' },
                      hover: { border: '#2563eb', background: '#eff6ff' }
                  },
              },
              edges: {
                  font: {
                      color: '#64748b',
                      size: 11,
                      strokeWidth: 2,
                      strokeColor: '#fff',
                      align: 'top',
                      face: 'Inter'
                  },
                  color: {
                      color: '#cbd5e1',
                      highlight: '#2563eb',
                      hover: '#2563eb'
                  },
                  width: 1.5,
                  smooth: { type: 'curvedCW', roundness: 0.2 }
              },
              physics: {
                  enabled: true,
                  barnesHut: {
                      gravitationalConstant: -1500,
                      centralGravity: 0.2,
                      springLength: 100,
                      springConstant: 0.05,
                      damping: 0.09,
                      avoidOverlap: 0.5
                  },
                  stabilization: { iterations: 100 }
              },
              interaction: { hover: true, tooltipDelay: 100, zoomView: true }
          };
          
          network = new vis.Network(container, graphData, options);
          
      } catch (error) {
          console.error("Failed to render network:", error);
          networkGraphEl.innerHTML = '<div style="padding: 2rem; color: #64748b; text-align: center;">Could not load activity network.</div>';
      }
  }

  function populateList(element, items, emptyMessage) {
    element.innerHTML = '';
    if (items && items.length > 0) {
      items.forEach(item => {
        const li = document.createElement('li');
        li.textContent = item;
        element.appendChild(li);
      });
    } else {
      const li = document.createElement('li');
      li.textContent = emptyMessage;
      li.style.color = 'var(--text-muted)';
      li.style.background = 'transparent';
      li.style.border = 'none';
      element.appendChild(li);
    }
  }

  function copySarToClipboard() {
    const text = sarDraftContent.textContent;
    navigator.clipboard.writeText(text).then(() => {
      copySarBtn.textContent = 'Copied!';
      setTimeout(() => { copySarBtn.textContent = 'Copy Report'; }, 2000);
    }).catch(err => {
      console.error('Failed to copy text: ', err);
      alert('Failed to copy report.');
    });
  }

  async function sendManualEmail() {
    if (!currentInvestigationResult) return;
    const originalText = sendEmailBtn.textContent;
    sendEmailBtn.textContent = 'Sending...';
    sendEmailBtn.disabled = true;

    try {
      const response = await fetch(`${API_BASE}/alert/send/manual`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          investigate_result: currentInvestigationResult
        })
      });

      if (!response.ok) throw new Error('Email failed to send');
      sendEmailBtn.textContent = 'Sent Successfully!';
      sendEmailBtn.classList.remove('btn-primary');
      sendEmailBtn.classList.add('btn-success');
    } catch (error) {
      alert(error.message);
      sendEmailBtn.textContent = originalText;
      sendEmailBtn.disabled = false;
    }
  }

  function deleteReport() {
    if (confirm("Are you sure you want to delete this report? This action cannot be undone.")) {
      reportSection.classList.add('hidden');
      sarDraftContent.textContent = '';
      currentInvestigationResult.sar_draft = ''; // clear from local state
    }
  }
});