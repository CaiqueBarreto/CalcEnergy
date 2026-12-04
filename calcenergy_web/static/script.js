// Funções utilitárias globais do CalcEnergy.
// A lógica específica de cada tela fica no bloco {% block scripts %} de cada template.

function formatarMoeda(valor) {
    return 'R$ ' + valor.toFixed(2).replace('.', ',');
}
